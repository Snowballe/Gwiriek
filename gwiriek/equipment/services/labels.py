"""QR code labels linking each item to its field page.

A sheet is an A4 page of 3 x 7 labels of 70 x 42.4 mm, the common self-adhesive format.
Each label holds a QR code with the absolute URL of the item's field page, the internal
label, the model and the serial or lot number. The URL is built from the instance's base
URL, so labels printed by one instance open that instance.
"""

import io
from urllib.parse import urlsplit

from django.urls import reverse
from django.utils.translation import gettext as _
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas

from gwiriek.equipment.models import Item, ItemStatus
from gwiriek.equipment.services import items as item_services
from gwiriek.equipment.services.errors import InvalidDataError

COLUMNS = 3
ROWS = 7
LABELS_PER_SHEET = COLUMNS * ROWS
LABEL_WIDTH = A4[0] / COLUMNS
LABEL_HEIGHT = A4[1] / ROWS
QR_SIZE = 34 * mm
PADDING = 3 * mm


def field_item_url(base_url: str, item_id: int) -> str:
    """Absolute URL of an item's field page, the content of its QR code.

    Args:
        base_url: Scheme and host of the instance, e.g. ``https://epi.example.org``.
        item_id: Id of the item.

    Returns:
        The URL.

    Raises:
        InvalidDataError: If the base URL is not an http or https URL.
    """
    parts = urlsplit(base_url.strip())
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise InvalidDataError(
            _("The base URL must start with https:// or http://, e.g. https://epi.example.org."),
            {"fields": {"base_url": [_("Invalid URL.")]}},
        )
    return f"{parts.scheme}://{parts.netloc}{reverse('field:item', args=[item_id])}"


def label_items(item_refs: list[str] | None = None) -> list[Item]:
    """Items to label: the ones given, or every item not retired.

    Args:
        item_refs: Item references (see ``resolve_item``), in the order to print.

    Returns:
        The items.

    Raises:
        NotFoundError: If a reference matches no item.
        AmbiguousReferenceError: If a reference matches several items.
        InvalidDataError: If a reference is malformed.
    """
    if item_refs:
        return [item_services.resolve_item(ref) for ref in item_refs]
    return list(
        Item.objects.exclude(status=ItemStatus.RETIRED)
        .select_related("product_model__manufacturer")
        .order_by("label", "pk")
    )


def labels_pdf(items: list[Item], base_url: str, *, skip: int = 0) -> bytes:
    """Render QR labels as a PDF, one label per item.

    Args:
        items: Items to label, in order.
        base_url: Scheme and host of the instance, see :func:`field_item_url`.
        skip: Labels already used on the first sheet, left blank.

    Returns:
        The PDF document.

    Raises:
        InvalidDataError: If there is no item, the base URL is invalid or ``skip`` is out
            of range.
    """
    if not items:
        raise InvalidDataError(_("There is no item to label."))
    if not 0 <= skip < LABELS_PER_SHEET:
        raise InvalidDataError(
            _("The number of labels to skip must be between 0 and %(max)d.")
            % {"max": LABELS_PER_SHEET - 1},
            {"fields": {"skip": [_("Out of range.")]}},
        )
    urls = [field_item_url(base_url, item.pk) for item in items]

    buffer = io.BytesIO()
    canvas = Canvas(buffer, pagesize=A4)
    canvas.setTitle(_("Gwiriek item labels"))
    canvas.setCreator("Gwiriek")
    for position, (item, url) in enumerate(zip(items, urls, strict=True), start=skip):
        slot = position % LABELS_PER_SHEET
        if slot == 0 and position > skip:
            canvas.showPage()
        column, row = slot % COLUMNS, slot // COLUMNS
        _draw_label(canvas, item, url, column * LABEL_WIDTH, A4[1] - (row + 1) * LABEL_HEIGHT)
    canvas.save()
    return buffer.getvalue()


def _draw_label(canvas: Canvas, item: Item, url: str, x: float, y: float) -> None:
    widget = QrCodeWidget(url, barLevel="M")
    left, bottom, right, top = widget.getBounds()
    drawing = Drawing(
        QR_SIZE, QR_SIZE, transform=[QR_SIZE / (right - left), 0, 0, QR_SIZE / (top - bottom), 0, 0]
    )
    drawing.add(widget)
    drawing.drawOn(canvas, x + PADDING / 2, y + (LABEL_HEIGHT - QR_SIZE) / 2)

    text_x = x + QR_SIZE + PADDING
    text_width = LABEL_WIDTH - QR_SIZE - 1.5 * PADDING
    line_y = y + LABEL_HEIGHT - PADDING - 5 * mm
    pm = item.product_model
    lines: list[tuple[str, str, float]] = [
        (item.label or f"#{item.pk}", "Helvetica-Bold", 13),
        (pm.manufacturer.name, "Helvetica", 7.5),
        (pm.name, "Helvetica", 7.5),
    ]
    if item.serial_number:
        lines.append((_("S/N %(number)s") % {"number": item.serial_number}, "Helvetica", 7.5))
    if item.lot_number:
        lines.append((_("Lot %(number)s") % {"number": item.lot_number}, "Helvetica", 7.5))
    for text, font, size in lines:
        canvas.setFont(font, size)
        canvas.drawString(text_x, line_y, _fit(canvas, text, font, size, text_width))
        line_y -= size * 1.35
    canvas.setFont("Helvetica", 6)
    canvas.drawString(text_x, y + PADDING, f"Gwiriek #{item.pk}")


def _fit(canvas: Canvas, text: str, font: str, size: float, width: float) -> str:
    """Shorten ``text`` with an ellipsis until it fits ``width``."""
    if canvas.stringWidth(text, font, size) <= width:
        return text
    while text and canvas.stringWidth(text + "…", font, size) > width:
        text = text[:-1]
    return text + "…"
