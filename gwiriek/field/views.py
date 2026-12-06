"""Field pages: find an item, read its card and record an inspection from a phone.

Every view is wrapped by ``admin.site.admin_view`` in the URLs: the field pages are for
logged-in staff, like the admin. They call the equipment services and write nothing
through the ORM.
"""

from urllib.parse import urlsplit

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.urls import Resolver404, resolve, reverse
from django.utils.translation import gettext as _

from gwiriek.equipment.models import InspectionDecision, ItemStatus
from gwiriek.equipment.services import inspections as inspection_services
from gwiriek.equipment.services import items as item_services
from gwiriek.equipment.services.errors import InvalidDataError, NotFoundError, ServiceError
from gwiriek.equipment.services.register import assignment_text
from gwiriek.equipment.services.views import ItemDetail
from gwiriek.field.forms import FieldInspectionForm, add_service_error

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
    return render(request, "field/home.html", {"query": query, "error": error})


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
    return render(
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
    return render(request, "field/inspect.html", {"item": detail, "form": form})


def _recorded(item_id: int, inspection_id: int) -> HttpResponseRedirect:
    """Redirect to the item card, marked so the offline queue knows the record exists."""
    url = reverse("field:item", args=[item_id])
    return HttpResponseRedirect(f"{url}?{RECORDED_PARAM}={inspection_id}")


def _get_item(item_id: int) -> ItemDetail:
    try:
        return item_services.get_item(f"id:{item_id}")
    except NotFoundError as exc:
        raise Http404(exc.message) from exc
