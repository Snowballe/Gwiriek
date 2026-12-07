"""Safety register: the life records of PPE against falls from height, for inspection.

The register gathers, for every item, the identification fields of the Copalme guide
(§8.3), its dates, its indicative end of life, its assignments and its periodic
inspections (R4323-101 and 102). It is read-only: it builds on the life records kept by the
other services and never writes.

Retired items stay in the register :data:`RETENTION_YEARS` after their retirement
(D4711-3 and the Copalme guide), older ones on request.

:func:`safety_register` builds the register; :func:`register_csv` renders it as CSV and
:mod:`gwiriek.equipment.services.register_pdf` as PDF.
"""

import csv
import io
from collections.abc import Iterable
from dataclasses import replace
from datetime import date

from django.conf import settings
from django.db.models import Q
from django.utils import formats, timezone
from django.utils.translation import gettext as _

from gwiriek.equipment.models import (
    AssignmentKind,
    CheckResult,
    Family,
    InspectionDecision,
    ItemStatus,
)
from gwiriek.equipment.services._common import today as current_date
from gwiriek.equipment.services.end_of_life import DISCLAIMER, Basis, add_months
from gwiriek.equipment.services.errors import InvalidDataError
from gwiriek.equipment.services.items import detail_queryset, resolve_item
from gwiriek.equipment.services.views import (
    AssignmentView,
    EndOfLifeView,
    InspectionView,
    ItemDetail,
    RegisterEntry,
    SafetyRegister,
    item_detail,
)

#: Years a retired item's life record is kept after its retirement.
RETENTION_YEARS = 5


def company_identity() -> tuple[str, str]:
    """Return the user company's name and details (Copalme field 12), from the settings."""
    return (
        getattr(settings, "GWIRIEK_COMPANY_NAME", ""),
        getattr(settings, "GWIRIEK_COMPANY_DETAILS", ""),
    )


def safety_register(
    *,
    item_refs: Iterable[int | str] | None = None,
    item_ids: Iterable[int] | None = None,
    family: str | None = None,
    inspected_from: date | None = None,
    inspected_until: date | None = None,
    include_old_retired: bool = False,
    today: date | None = None,
) -> SafetyRegister:
    """Build the safety register.

    Args:
        item_refs: Keep only these items (id, internal label or serial number, see
            :func:`gwiriek.equipment.services.items.resolve_item`).
        item_ids: Keep only these item ids (unknown ids are ignored).
        family: Keep only this product family.
        inspected_from: First day of a campaign: keep only items inspected from this day,
            with only those inspections.
        inspected_until: Last day of a campaign, same effect.
        include_old_retired: Also list items retired more than :data:`RETENTION_YEARS` ago.
            Items asked for by reference or id are always listed.
        today: Reference day, defaults to today.

    Returns:
        The register, items in catalogue order.

    Raises:
        InvalidDataError: If the family is unknown or the period ends before it starts.
        NotFoundError: If an item reference matches nothing.
        AmbiguousReferenceError: If an item reference matches several items.
    """
    today = today or current_date()
    if inspected_from and inspected_until and inspected_from > inspected_until:
        raise InvalidDataError(_("The period ends before it starts."))
    qs = detail_queryset()
    selected = item_refs is not None or item_ids is not None
    if item_refs is not None:
        qs = qs.filter(pk__in=[resolve_item(ref).pk for ref in item_refs])
    if item_ids is not None:
        qs = qs.filter(pk__in=list(item_ids))
    if family:
        if family not in Family.values:
            raise InvalidDataError(
                _("Unknown family %(family)s.") % {"family": family},
                {"allowed": list(Family.values)},
            )
        qs = qs.filter(product_model__family=family)
    if not include_old_retired and not selected:
        cutoff = add_months(today, -12 * RETENTION_YEARS)
        qs = qs.exclude(Q(status=ItemStatus.RETIRED) & Q(retired_on__lt=cutoff))
    campaign = inspected_from is not None or inspected_until is not None

    entries = []
    for item in qs.prefetch_related("product_model__standards"):
        detail = item_detail(item, today)
        if campaign:
            kept = [
                i
                for i in detail.inspections
                if (inspected_from is None or i.inspected_on >= inspected_from)
                and (inspected_until is None or i.inspected_on <= inspected_until)
            ]
            if not kept:
                continue
            detail = replace(detail, inspections=kept)
        retirements = [c for c in detail.status_history if c.to_status == ItemStatus.RETIRED]
        entries.append(
            RegisterEntry(
                item=detail,
                manufacturer_contact=_manufacturer_contact(item.product_model.manufacturer),
                reference=item.product_model.reference,
                standards=sorted(s.code for s in item.product_model.standards.all()),
                retirement_reason=retirements[-1].reason if retirements else "",
            )
        )

    name, details = company_identity()
    return SafetyRegister(
        company_name=name,
        company_details=details,
        generated_at=timezone.now(),
        as_of=today,
        inspected_from=inspected_from,
        inspected_until=inspected_until,
        retention_years=RETENTION_YEARS,
        includes_old_retired=include_old_retired,
        entries=entries,
        disclaimer=str(DISCLAIMER),
    )


def _manufacturer_contact(manufacturer: object) -> str:
    parts = [getattr(manufacturer, "contact", ""), getattr(manufacturer, "website", "")]
    return " - ".join(p.strip() for p in parts if p and p.strip())


# --- Presentation helpers shared by the CSV and PDF renderings ------------------------------


def fmt_date(value: date | None) -> str:
    """Format a date as dd/mm/yyyy, or an empty string."""
    return value.strftime("%d/%m/%Y") if value else ""


def fmt_number(value: float | None) -> str:
    """Format a number with the active language's decimal separator."""
    return "" if value is None else formats.number_format(value, use_l10n=True)


def end_of_life_text(eol: EndOfLifeView) -> str:
    """Describe an indicative end of life in a few words."""
    if eol.end_date is not None:
        text = fmt_date(eol.end_date)
        if eol.basis == Basis.PARTIAL:
            text += " " + _("(at most)")
        return text
    return {
        Basis.UNLIMITED: _("No limit stated by the manufacturer"),
        Basis.PENDING: _("Starts when put into service"),
    }.get(Basis(eol.basis), _("To determine from the instructions"))


def assignment_text(assignment: AssignmentView | None) -> str:
    """Describe who or where an item is assigned to."""
    if assignment is None:
        return ""
    if assignment.kind == AssignmentKind.PERSON:
        return assignment.person or ""
    label = str(AssignmentKind(assignment.kind).label)
    return f"{label} {assignment.location}".strip()


def rope_text(item: ItemDetail) -> str:
    """Summarise the rope fields (Copalme field 6), empty for other items."""
    parts = []
    if item.rope_diameter_mm is not None:
        parts.append(f"{fmt_number(item.rope_diameter_mm)} mm")
    if item.rope_length_m is not None:
        parts.append(f"{fmt_number(item.rope_length_m)} m")
    if item.rope_type:
        parts.append(_("type %(type)s") % {"type": item.rope_type})
    if item.rope_terminations:
        parts.append(item.rope_terminations)
    return ", ".join(parts)


def failed_points(inspection: InspectionView) -> list[str]:
    """Checklist points found not compliant."""
    return [r.point for r in inspection.checklist if r.result == CheckResult.NOK]


def report_text(inspection: InspectionView) -> str:
    """Where the inspection report is: attached file, or receipt date and archive place."""
    if inspection.report:
        return _("Attached: %(file)s") % {"file": inspection.report.rsplit("/", 1)[-1]}
    parts = []
    if inspection.report_received_on:
        parts.append(_("received on %(date)s") % {"date": fmt_date(inspection.report_received_on)})
    if inspection.report_archive_location:
        parts.append(_("archived at %(place)s") % {"place": inspection.report_archive_location})
    return ", ".join(parts)


def inspector_text(inspection: InspectionView) -> str:
    """Inspector's name and authorization reference as frozen in the record."""
    reference = str(inspection.inspector_snapshot.get("authorization_reference") or "")
    if reference:
        return f"{inspection.inspector} ({reference})"
    return inspection.inspector


def item_identity(item: ItemDetail) -> str:
    """Serial or lot number, labelled."""
    if item.serial_number:
        return _("S/N %(number)s") % {"number": item.serial_number}
    return _("Lot %(number)s") % {"number": item.lot_number}


# --- CSV ------------------------------------------------------------------------------------


def register_csv(register: SafetyRegister) -> str:
    """Render the register as CSV: one row per inspection, one for an item never inspected.

    Args:
        register: The register from :func:`safety_register`.

    Returns:
        CSV text with a header row, separated by semicolons for spreadsheet software set to
        French. Dates are ISO 8601.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\n")
    writer.writerow(
        [
            _("Company"),
            _("Item ID"),
            _("Internal label"),
            _("Family"),
            _("Manufacturer"),
            _("Manufacturer contact"),
            _("Model"),
            _("Reference"),
            _("Standards"),
            _("Serial number"),
            _("Lot number"),
            _("Date of manufacture"),
            _("Date of purchase"),
            _("Date put into service"),
            _("End of life (indicative, to confirm against the instructions)"),
            _("Rope diameter (mm)"),
            _("Rope length (m)"),
            _("Rope type"),
            _("Rope terminations"),
            _("Status"),
            _("Date retired"),
            _("Retirement reason"),
            _("Assigned to"),
            _("Inspection date"),
            _("Inspector"),
            _("Inspector authorization"),
            _("Decision"),
            _("Points not compliant"),
            _("Observations"),
            _("Next inspection due"),
            _("Report"),
            _("Recorded by"),
            _("Recorded at"),
            _("Signed by the inspector"),
        ]
    )
    for entry in register.entries:
        item = entry.item
        eol = item.end_of_life
        base = [
            register.company_name,
            item.id,
            item.label,
            Family(item.family).label,
            item.manufacturer,
            entry.manufacturer_contact,
            item.product_model,
            entry.reference,
            ", ".join(entry.standards),
            item.serial_number,
            item.lot_number,
            _iso(item.manufactured_on),
            _iso(item.purchased_on),
            _iso(item.in_service_on),
            _iso(eol.end_date) if eol.end_date else end_of_life_text(eol),
            fmt_number(item.rope_diameter_mm),
            fmt_number(item.rope_length_m),
            item.rope_type,
            item.rope_terminations,
            ItemStatus(item.status).label,
            _iso(item.retired_on),
            entry.retirement_reason,
            assignment_text(item.current_assignment),
        ]
        if not item.inspections:
            writer.writerow([*base, *[""] * 11])
            continue
        for inspection in reversed(item.inspections):  # oldest first
            writer.writerow(
                [
                    *base,
                    _iso(inspection.inspected_on),
                    inspection.inspector,
                    inspection.inspector_snapshot.get("authorization_reference") or "",
                    InspectionDecision(inspection.decision).label,
                    "; ".join(failed_points(inspection)),
                    inspection.comment,
                    _iso(inspection.next_due_on),
                    report_text(inspection),
                    inspection.actor,
                    timezone.localtime(inspection.created_at).strftime("%Y-%m-%d %H:%M"),
                    _("yes") if inspection.signature else "",
                ]
            )
    return buffer.getvalue()


def _iso(value: date | None) -> str:
    return value.isoformat() if value else ""
