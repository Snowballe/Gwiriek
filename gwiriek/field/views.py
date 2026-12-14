"""Field pages: find an item, read its card and record an inspection from a phone.

The pages are wrapped by ``admin.site.admin_view`` in the URLs: they are for logged-in
staff, like the admin. They call the equipment services and write nothing through the ORM.
The web app manifest, the service worker and the offline page hold no data and are public:
browsers fetch them without following a login redirect.
"""

from urllib.parse import urlsplit

from django.conf import settings
from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.urls import Resolver404, resolve, reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from gwiriek.equipment.models import InspectionDecision, ItemStatus
from gwiriek.equipment.services import inspections as inspection_services
from gwiriek.equipment.services import items as item_services
from gwiriek.equipment.services.errors import InvalidDataError, NotFoundError, ServiceError
from gwiriek.equipment.services.register import assignment_text
from gwiriek.equipment.services.views import ItemDetail
from gwiriek.field.forms import FieldInspectionForm, add_service_error
from gwiriek.field.pwa import (
    CACHEABLE_HEADER,
    SHELL_ASSETS,
    asset_version,
    page_context,
    render_page,
)

#: Session key remembering the inspector last chosen on this device.
INSPECTOR_SESSION_KEY = "gwiriek_field_inspector"
#: Query parameter of the redirect after a recorded inspection, read by the offline queue.
RECORDED_PARAM = "recorded"
#: Inspections shown on the item card, latest first.
RECENT_INSPECTIONS = 3


def actor_for(request: HttpRequest) -> str:
    """Name the logged-in user in audit records, marking the field pages as the source."""
    return f"field:{request.user.get_username()}"


def home(request: HttpRequest) -> HttpResponse:
    """Find an item by internal label, serial number, id or the URL of its QR label."""
    query = request.GET.get("q", "").strip()
    error = ""
    if query:
        try:
            found = item_services.resolve_item(_ref_from_query(request, query))
        except ServiceError as exc:
            error = exc.message
        else:
            return HttpResponseRedirect(reverse("field:item", args=[found.pk]))
    return render_page(
        request, "field/home.html", {"query": query, "error": error}, cacheable=not query
    )


def _ref_from_query(request: HttpRequest, query: str) -> str:
    """Turn the URL of a QR label into an ``id:`` reference; leave anything else.

    Args:
        request: The current request, whose host the label must match.
        query: What was typed or scanned.

    Returns:
        An item reference for :func:`~gwiriek.equipment.services.items.resolve_item`.

    Raises:
        InvalidDataError: If the URL is a label printed by another instance, whose ids
            mean other items.
    """
    parts = urlsplit(query)
    if not parts.path.startswith("/"):
        return query
    try:
        match = resolve(parts.path)
    except Resolver404:
        return query
    if match.view_name != "field:item":
        return query
    if parts.netloc and parts.netloc != request.get_host():
        raise InvalidDataError(
            _("This label was printed by another Gwiriek instance (%(host)s).")
            % {"host": parts.netloc}
        )
    return f"id:{match.kwargs['item_id']}"


def item(request: HttpRequest, item_id: int) -> HttpResponse:
    """Card of an item: status, end of life, next inspection, assignment, last checks."""
    detail = _get_item(item_id)
    return render_page(
        request,
        "field/item.html",
        {
            "item": detail,
            "inspections": [
                (ins, InspectionDecision(ins.decision).label)
                for ins in detail.inspections[:RECENT_INSPECTIONS]
            ],
            "status_label": ItemStatus(detail.status).label,
            "assigned_to": assignment_text(detail.current_assignment),
            "can_inspect": detail.status != ItemStatus.RETIRED,
        },
    )


def inspect(request: HttpRequest, item_id: int) -> HttpResponse:
    """Record a periodic inspection with the item's checklist and a drawn signature."""
    detail = _get_item(item_id)
    if request.method == "POST":
        already = inspection_services.find_by_client_reference(
            str(request.POST.get("submission_id", ""))
        )
        if already is not None and already.item_id == item_id:
            # Sent again by a phone that lost the connection: it is recorded already.
            messages.success(request, _("Inspection recorded."))
            return _recorded(item_id, already.id)
    obj = item_services.resolve_item(f"id:{item_id}")
    if obj.status == ItemStatus.RETIRED:
        messages.error(request, _("A retired item cannot be inspected."))
        return HttpResponseRedirect(reverse("field:item", args=[item_id]))

    if request.method == "POST":
        form = FieldInspectionForm(request.POST, request.FILES, item=obj)
        if form.is_valid():
            data = form.cleaned_data
            try:
                recorded = inspection_services.record_inspection(
                    f"id:{item_id}",
                    inspector_id=data["inspector"].pk,
                    decision=data["decision"],
                    results=form.results(),
                    actor=actor_for(request),
                    inspected_on=data["inspected_on"],
                    next_due_on=data.get("next_due_on"),
                    comment=data.get("comment", ""),
                    report=data.get("report") or None,
                    report_received_on=data.get("report_received_on"),
                    report_archive_location=data.get("report_archive_location", ""),
                    signature=data["signature"],
                    client_reference=data.get("submission_id", ""),
                )
            except ServiceError as exc:
                add_service_error(form, exc)
            else:
                request.session[INSPECTOR_SESSION_KEY] = data["inspector"].pk
                messages.success(request, _("Inspection recorded."))
                return _recorded(item_id, recorded.id)
    else:
        form = FieldInspectionForm(
            item=obj, initial={"inspector": request.session.get(INSPECTOR_SESSION_KEY)}
        )
    return render_page(
        request,
        "field/inspect.html",
        {"item": detail, "form": form},
        cacheable=request.method != "POST",
    )


def _recorded(item_id: int, inspection_id: int) -> HttpResponseRedirect:
    """Redirect to the item card, marked so the offline queue knows the record exists."""
    url = reverse("field:item", args=[item_id])
    return HttpResponseRedirect(f"{url}?{RECORDED_PARAM}={inspection_id}")


def _get_item(item_id: int) -> ItemDetail:
    try:
        return item_services.get_item(f"id:{item_id}")
    except NotFoundError as exc:
        raise Http404(exc.message) from exc


# --- Progressive web app --------------------------------------------------------------------


def manifest(request: HttpRequest) -> JsonResponse:
    """Web app manifest: installs the field pages on the home screen, full screen."""
    name = settings.GWIRIEK_COMPANY_NAME or "Gwiriek"
    icons = [
        ("field/icons/icon-192.png", "192x192", "any"),
        ("field/icons/icon-512.png", "512x512", "any"),
        ("field/icons/icon-maskable-512.png", "512x512", "maskable"),
    ]
    version = asset_version()
    data = {
        "name": _("%(name)s field inspections") % {"name": name},
        "short_name": "Gwiriek",
        "description": _("PPE inspections on site, also offline."),
        "lang": request.LANGUAGE_CODE,
        "id": reverse("field:home"),
        "start_url": reverse("field:home"),
        "scope": reverse("field:home"),
        "display": "standalone",
        "orientation": "portrait",
        "background_color": settings.GWIRIEK_THEME_BACKGROUND,
        "theme_color": settings.GWIRIEK_THEME_COLOR,
        "icons": [
            {
                "src": f"{static(path)}?v={version}",
                "sizes": sizes,
                "type": "image/png",
                "purpose": purpose,
            }
            for path, sizes, purpose in icons
        ],
    }
    return JsonResponse(
        data, content_type="application/manifest+json", json_dumps_params={"ensure_ascii": False}
    )


def service_worker(request: HttpRequest) -> HttpResponse:
    """Service worker script, served under ``field/`` so that its scope is the field pages."""
    version = asset_version()
    response = render(
        request,
        "field/sw.js",
        {
            "version": version,
            "shell": [f"{static(path)}?v={version}" for path in SHELL_ASSETS],
            "offline_url": reverse("field:offline"),
            "scope": reverse("field:home"),
            "login_path": reverse("admin:login"),
            "cacheable_header": CACHEABLE_HEADER,
        },
        content_type="text/javascript; charset=utf-8",
    )
    response["Cache-Control"] = "no-cache"
    return response


def offline(request: HttpRequest) -> HttpResponse:
    """Page shown by the service worker when a page is neither reachable nor kept offline."""
    return render(request, "field/offline.html", page_context())


def offline_index(request: HttpRequest) -> JsonResponse:
    """Items not retired with the pages to keep offline, and what finds them by label.

    The home page uses the item references to find an item without a connection; the
    service worker downloads the pages.
    """
    pages = [reverse("field:home")]
    found = []
    for summary in item_services.list_items(
        statuses=[s for s in ItemStatus.values if s != ItemStatus.RETIRED]
    ):
        item_url = reverse("field:item", args=[summary.id])
        pages += [item_url, reverse("field:inspect", args=[summary.id])]
        found.append(
            {
                "url": item_url,
                "label": summary.label,
                "serial_number": summary.serial_number,
                "lot_number": summary.lot_number,
                "name": f"{summary.manufacturer} {summary.product_model}",
            }
        )
    response = JsonResponse(
        {"prepared_at": timezone.now().isoformat(), "pages": pages, "items": found}
    )
    response["Cache-Control"] = "no-store"
    return response
