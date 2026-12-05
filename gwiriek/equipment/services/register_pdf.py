"""PDF rendering of the safety register: a cover page, then one life record per page.

Every page carries the company, the generation date and the page number; the cover and
every life record repeat that end-of-life dates are indicative.
"""

import io
from typing import Any

from django.core.files.storage import default_storage
from django.utils import timezone
from django.utils.translation import gettext as _
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    Flowable,
    Image,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.platypus.flowables import KeepTogether

from gwiriek.equipment.models import AssignmentKind, Family, InspectionDecision, ItemStatus
from gwiriek.equipment.services.register import (
    assignment_text,
    end_of_life_text,
    failed_points,
    fmt_date,
    inspector_text,
    item_identity,
    report_text,
    rope_text,
)
from gwiriek.equipment.services.views import InspectionView, RegisterEntry, SafetyRegister

MARGIN = 15 * mm
GRID = colors.HexColor("#b0b0b0")
HEADER_BG = colors.HexColor("#e8e8e8")
ALERT = colors.HexColor("#ba2121")


def _styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=base["BodyText"], fontSize=9, leading=11.5)
    return {
        "title": ParagraphStyle("title", parent=base["Title"], fontSize=18, alignment=TA_LEFT),
        "h1": ParagraphStyle("h1", parent=base["Heading1"], fontSize=14, spaceAfter=4),
        "h2": ParagraphStyle("h2", parent=base["Heading2"], fontSize=11, spaceBefore=8),
        "body": body,
        "small": ParagraphStyle("small", parent=body, fontSize=7.5, leading=9.5),
        "cell": ParagraphStyle("cell", parent=body, fontSize=8, leading=10),
        "cellb": ParagraphStyle(
            "cellb", parent=body, fontSize=8, leading=10, fontName="Helvetica-Bold"
        ),
        "alert": ParagraphStyle("alert", parent=body, textColor=ALERT),
    }


def _esc(value: Any) -> str:
    """Escape text for ReportLab's mini markup, keeping line breaks."""
    text = str(value or "")
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return text.replace("\n", "<br/>")


class _RegisterPdf:
    def __init__(self, register: SafetyRegister) -> None:
        self.register = register
        self.styles = _styles()
        self.width = A4[0] - 2 * MARGIN

    def p(self, text: Any, style: str = "body") -> Paragraph:
        return Paragraph(_esc(text), self.styles[style])

    def cell(self, text: Any, bold: bool = False) -> Paragraph:
        return Paragraph(_esc(text), self.styles["cellb" if bold else "cell"])

    def inspector_cell(self, inspection: InspectionView) -> Flowable:
        """Inspector's name and authorization, with the drawn signature when there is one."""
        text = self.cell(inspector_text(inspection))
        image = self.signature_image(inspection.signature, 0.17 * self.width - 6)
        if image is None:
            return text
        cell = Table([[text], [image]], colWidths=[0.17 * self.width - 6])
        cell.setStyle(
            TableStyle(
                [("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]
            )
        )
        return cell

    def signature_image(self, name: str, max_width: float) -> Image | None:
        """Signature image scaled to the column, or ``None`` if absent or unreadable."""
        if not name:
            return None
        try:
            with default_storage.open(name, "rb") as fh:
                data = io.BytesIO(fh.read())
            width, height = ImageReader(data).getSize()
        except (OSError, ValueError):
            return None
        data.seek(0)
        scale = min(max_width / width, 14 * mm / height, 1.0)
        return Image(data, width=width * scale, height=height * scale, hAlign="LEFT")

    def table(self, rows: list[list[Any]], widths: list[float], header: bool = True) -> Table:
        data = [
            [c if isinstance(c, Flowable) else self.cell(c, bold=header and i == 0) for c in row]
            for i, row in enumerate(rows)
        ]
        table = Table(
            data, colWidths=[w * self.width for w in widths], repeatRows=1 if header else 0
        )
        style: list[Any] = [
            ("GRID", (0, 0), (-1, -1), 0.4, GRID),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ]
        if header:
            style.append(("BACKGROUND", (0, 0), (-1, 0), HEADER_BG))
        table.setStyle(TableStyle(style))
        return table

    def fields(self, pairs: list[tuple[str, Any]]) -> Table:
        """Two label/value columns side by side."""
        half = (len(pairs) + 1) // 2
        left, right = pairs[:half], pairs[half:]
        rows = []
        for i in range(half):
            row: list[Any] = [self.cell(left[i][0], bold=True), self.cell(left[i][1])]
            if i < len(right):
                row += [self.cell(right[i][0], bold=True), self.cell(right[i][1])]
            else:
                row += ["", ""]
            rows.append(row)
        table = Table(rows, colWidths=[w * self.width for w in (0.17, 0.33, 0.17, 0.33)])
        table.setStyle(
            TableStyle(
                [
                    ("GRID", (0, 0), (-1, -1), 0.4, GRID),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("BACKGROUND", (0, 0), (0, -1), HEADER_BG),
                    ("BACKGROUND", (2, 0), (2, -1), HEADER_BG),
                    ("LEFTPADDING", (0, 0), (-1, -1), 3),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ]
            )
        )
        return table

    # --- Cover ------------------------------------------------------------------------------

    def cover(self) -> list[Flowable]:
        r = self.register
        story: list[Flowable] = [
            self.p(_("Safety register: PPE against falls from height"), "title"),
            self.p(r.company_name or _("Company not configured (GWIRIEK_COMPANY_NAME)"), "h1"),
        ]
        if r.company_details:
            story.append(self.p(r.company_details))
        story.append(Spacer(1, 6 * mm))
        if r.inspected_from or r.inspected_until:
            period = _("Inspections from %(start)s to %(end)s") % {
                "start": fmt_date(r.inspected_from) or "...",
                "end": fmt_date(r.inspected_until) or "...",
            }
        else:
            period = _("Complete life records")
        retention = (
            _("All retired items")
            if r.includes_old_retired
            else _("Retired items kept %(years)d years after retirement")
            % {"years": r.retention_years}
        )
        story.append(
            self.fields(
                [
                    (
                        _("Generated on"),
                        timezone.localtime(r.generated_at).strftime("%d/%m/%Y %H:%M"),
                    ),
                    (_("Situation as of"), fmt_date(r.as_of)),
                    (_("Scope"), period),
                    (_("Retired items"), retention),
                    (_("Items"), len(r.entries)),
                    (_("Inspections"), sum(len(e.item.inspections) for e in r.entries)),
                ]
            )
        )
        story += [
            Spacer(1, 6 * mm),
            self.p(
                _(
                    "Register kept under articles R4323-99 to R4323-103 of the French labour "
                    "code and the arrêté of 19 March 1993: PPE against falls from height are "
                    "inspected at least every 12 months by a qualified person and disposed "
                    "of in due time. Life records are kept 5 years after disposal (D4711-3)."
                )
            ),
            Spacer(1, 3 * mm),
            self.p(_("End-of-life dates: %(disclaimer)s") % {"disclaimer": r.disclaimer}, "alert"),
        ]
        if r.entries:
            story += [Spacer(1, 6 * mm), self.p(_("Contents"), "h2"), self.summary()]
        return story

    def summary(self) -> Table:
        rows: list[list[Any]] = [
            [_("ID"), _("Label"), _("Item"), _("Status"), _("End of life"), _("Next inspection")]
        ]
        for e in self.register.entries:
            i = e.item
            nxt = "-" if i.status == ItemStatus.RETIRED else fmt_date(i.next_inspection.due_on)
            rows.append(
                [
                    i.id,
                    i.label,
                    f"{i.manufacturer} {i.product_model} ({item_identity(i)})",
                    ItemStatus(i.status).label,
                    end_of_life_text(i.end_of_life),
                    nxt or _("now"),
                ]
            )
        return self.table(rows, [0.06, 0.1, 0.42, 0.13, 0.15, 0.14])

    # --- Life record ------------------------------------------------------------------------

    def life_record(self, entry: RegisterEntry) -> list[Flowable]:
        i = entry.item
        title = f"{i.label + ' - ' if i.label else ''}{i.manufacturer} {i.product_model}"
        eol = end_of_life_text(i.end_of_life)
        if i.end_of_life.expired:
            eol += " " + _("(passed)")
        story: list[Flowable] = [
            self.p(_("Life record"), "small"),
            self.p(title, "h1"),
        ]
        pairs: list[tuple[str, Any]] = [
            (_("Family"), Family(i.family).label),
            (_("Manufacturer"), i.manufacturer),
            (_("Manufacturer contact"), entry.manufacturer_contact),
            (_("Model"), i.product_model),
            (_("Reference"), entry.reference),
            (_("Standards"), ", ".join(entry.standards)),
            (_("Serial number"), i.serial_number),
            (_("Lot number"), i.lot_number),
            (_("Internal label"), i.label),
            (_("Item ID"), i.id),
            (_("Date of manufacture"), fmt_date(i.manufactured_on)),
            (_("Date of purchase"), fmt_date(i.purchased_on)),
            (_("Date put into service"), fmt_date(i.in_service_on)),
            (_("End of life (indicative)"), eol),
            (_("Status"), ItemStatus(i.status).label),
            (_("Assigned to"), assignment_text(i.current_assignment)),
        ]
        rope = rope_text(i)
        if rope or i.family == Family.ROPE:
            pairs.append((_("Rope"), rope))
        if i.retired_on:
            pairs += [
                (_("Date retired"), fmt_date(i.retired_on)),
                (_("Retirement reason"), entry.retirement_reason),
            ]
        if i.status != ItemStatus.RETIRED:
            pairs.append((_("Next inspection due"), fmt_date(i.next_inspection.due_on) or _("now")))
        story.append(self.fields(pairs))
        if i.notes:
            story += [
                Spacer(1, 2 * mm),
                self.p(_("Notes: %(notes)s") % {"notes": i.notes}, "small"),
            ]
        story.append(self.p(i.end_of_life.disclaimer, "small"))

        story.append(self.p(_("Periodic inspections"), "h2"))
        if i.inspections:
            rows: list[list[Any]] = [
                [
                    _("Date"),
                    _("Inspector"),
                    _("Decision"),
                    _("Observations"),
                    _("Next due"),
                    _("Report"),
                    _("Recorded by"),
                ]
            ]
            for ins in reversed(i.inspections):  # oldest first
                observations = []
                failed = failed_points(ins)
                if failed:
                    observations.append(
                        _("Not compliant: %(points)s") % {"points": "; ".join(failed)}
                    )
                if ins.comment:
                    observations.append(ins.comment)
                rows.append(
                    [
                        fmt_date(ins.inspected_on),
                        self.inspector_cell(ins),
                        InspectionDecision(ins.decision).label,
                        "\n".join(observations),
                        fmt_date(ins.next_due_on) or "-",
                        report_text(ins),
                        f"{ins.actor}\n"
                        + timezone.localtime(ins.created_at).strftime("%d/%m/%Y %H:%M"),
                    ]
                )
            story.append(self.table(rows, [0.1, 0.17, 0.12, 0.25, 0.1, 0.13, 0.13]))
        else:
            story.append(self.p(_("No inspection recorded.")))

        story.append(self.p(_("Assignments"), "h2"))
        if i.assignments:
            rows = [[_("From"), _("Until"), _("Assigned to"), _("By"), _("Notes")]]
            for a in reversed(i.assignments):  # oldest first
                rows.append(
                    [
                        fmt_date(a.started_on),
                        fmt_date(a.ended_on) or _("current"),
                        assignment_text(a) or AssignmentKind(a.kind).label,
                        a.actor,
                        a.notes,
                    ]
                )
            story.append(self.table(rows, [0.12, 0.12, 0.3, 0.18, 0.28]))
        else:
            story.append(self.p(_("No assignment recorded.")))

        story.append(self.p(_("Status history"), "h2"))
        rows = [[_("Date"), _("Previous status"), _("New status"), _("By"), _("Reason")]]
        for c in i.status_history:
            rows.append(
                [
                    timezone.localtime(c.changed_at).strftime("%d/%m/%Y %H:%M"),
                    ItemStatus(c.from_status).label if c.from_status else "-",
                    ItemStatus(c.to_status).label,
                    c.actor,
                    c.reason,
                ]
            )
        story.append(KeepTogether(self.table(rows, [0.16, 0.16, 0.16, 0.18, 0.34])))
        return story

    # --- Document ---------------------------------------------------------------------------

    def footer(self, canvas: Canvas, doc: Any) -> None:
        r = self.register
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor("#555555"))
        left = " - ".join(
            part
            for part in (
                r.company_name,
                _("Safety register generated on %(date)s")
                % {"date": timezone.localtime(r.generated_at).strftime("%d/%m/%Y %H:%M")},
            )
            if part
        )
        canvas.drawString(MARGIN, 8 * mm, left)
        canvas.drawRightString(
            A4[0] - MARGIN, 8 * mm, _("Page %(page)d") % {"page": canvas.getPageNumber()}
        )
        canvas.restoreState()

    def render(self) -> bytes:
        buffer = io.BytesIO()
        doc = SimpleDocTemplate(
            buffer,
            pagesize=A4,
            leftMargin=MARGIN,
            rightMargin=MARGIN,
            topMargin=MARGIN,
            bottomMargin=MARGIN + 4 * mm,
            title=_("Safety register"),
            author=self.register.company_name or "Gwiriek",
            creator="Gwiriek",
        )
        story = self.cover()
        for entry in self.register.entries:
            story.append(PageBreak())
            story += self.life_record(entry)
        doc.build(story, onFirstPage=self.footer, onLaterPages=self.footer)
        return buffer.getvalue()


def register_pdf(register: SafetyRegister) -> bytes:
    """Render the register as a PDF document.

    Args:
        register: The register from :func:`gwiriek.equipment.services.register.safety_register`.

    Returns:
        The PDF file content: a cover page with a summary, then one life record per item.
    """
    return _RegisterPdf(register).render()
