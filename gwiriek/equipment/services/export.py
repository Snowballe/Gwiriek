"""Full export of an instance: every record as JSON, and optionally every file in a ZIP.

The export is what makes leaving Gwiriek possible (reversibility): catalogue, people,
inspectors, items with their life records (status log, assignments, inspections,
attachments) and the files they refer to. It is read-only.

The JSON document is versioned by :data:`FORMAT` and :data:`FORMAT_VERSION`; its structure
is :class:`~gwiriek.equipment.services.views.DataExport`. The archive holds
``export.json`` and the files under ``files/<path in the media storage>``.
"""

import json
import shutil
import zipfile
from typing import BinaryIO

from django.core.files.storage import default_storage
from django.utils import timezone

from gwiriek import get_version
from gwiriek.equipment.models import Inspector, Manufacturer, Person, ProductModel
from gwiriek.equipment.models import Standard as StandardModel
from gwiriek.equipment.services._common import today as current_date
from gwiriek.equipment.services.end_of_life import DISCLAIMER
from gwiriek.equipment.services.items import detail_queryset
from gwiriek.equipment.services.register import company_identity
from gwiriek.equipment.services.views import (
    DataExport,
    StandardView,
    inspector_view,
    item_detail,
    manufacturer_view,
    person_view,
    product_model_detail,
    to_jsonable,
)

#: Identifies a Gwiriek export document.
FORMAT = "gwiriek-export"
#: Incremented when a change to the document would break a reader.
FORMAT_VERSION = 1
#: Name of the JSON document inside an archive.
ARCHIVE_DOCUMENT = "export.json"
#: Directory of the files inside an archive.
ARCHIVE_FILES = "files/"
#: Lists the files that were referenced but missing from the storage, when there are any.
ARCHIVE_MISSING = "missing-files.txt"


def export_data() -> DataExport:
    """Gather every record of the instance.

    E-mail digest logs and admin accounts are not exported: they are operational data, not
    PPE records.

    Returns:
        The export, records ordered by id.
    """
    today = current_date()
    items = [item_detail(item, today) for item in detail_queryset().order_by("pk")]
    inspectors = Inspector.objects.select_related("person").order_by("pk")
    referenced = (
        {a.file for i in items for a in i.attachments}
        | {ins.report for i in items for ins in i.inspections}
        | {ins.signature for i in items for ins in i.inspections}
        | {i.authorization_document.name or "" for i in inspectors}
    )
    files = sorted(referenced - {""})
    name, details = company_identity()
    return DataExport(
        format=FORMAT,
        format_version=FORMAT_VERSION,
        gwiriek_version=get_version(),
        exported_at=timezone.now(),
        company_name=name,
        company_details=details,
        standards=[
            StandardView(code=s.code, title=s.title) for s in StandardModel.objects.order_by("pk")
        ],
        manufacturers=[manufacturer_view(m) for m in Manufacturer.objects.order_by("pk")],
        product_models=[
            product_model_detail(pm)
            for pm in ProductModel.objects.select_related("manufacturer")
            .prefetch_related("standards")
            .order_by("pk")
        ],
        people=[person_view(p) for p in Person.objects.order_by("pk")],
        inspectors=[inspector_view(i, today) for i in inspectors],
        items=items,
        files=files,
        disclaimer=str(DISCLAIMER),
    )


def export_json(data: DataExport) -> str:
    """Render an export as an indented JSON document.

    Args:
        data: The export from :func:`export_data`.

    Returns:
        UTF-8 JSON text.
    """
    return json.dumps(to_jsonable(data), ensure_ascii=False, indent=2) + "\n"


def write_archive(data: DataExport, target: BinaryIO) -> list[str]:
    """Write a ZIP archive with the JSON document and every file it refers to.

    Args:
        data: The export from :func:`export_data`.
        target: Binary stream the archive is written to.

    Returns:
        Paths referenced by the export but missing from the storage; they are also listed
        in ``missing-files.txt`` inside the archive.
    """
    missing = []
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(ARCHIVE_DOCUMENT, export_json(data))
        for name in data.files:
            if not default_storage.exists(name):
                missing.append(name)
                continue
            with (
                default_storage.open(name, "rb") as source,
                archive.open(ARCHIVE_FILES + name, "w") as dest,
            ):
                shutil.copyfileobj(source, dest)
        if missing:
            archive.writestr(ARCHIVE_MISSING, "\n".join(missing) + "\n")
    return missing
