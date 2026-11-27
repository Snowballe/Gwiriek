"""Import of items from a generic CSV file, to start from an existing spreadsheet.

One row is one item. Columns are recognised by name, in English (the canonical names of
:data:`COLUMNS`, written by :func:`import_template`) or by common French headers, whatever
their case and accents. Unknown columns are ignored and reported.

The file may be UTF-8 (with or without BOM) or Windows-1252, as spreadsheet software set to
French saves it; the separator (semicolon, comma or tab) is detected from the header.
Dates are ``YYYY-MM-DD``, ``DD/MM/YYYY`` or, when only the month is known, ``MM/YYYY``;
decimals take a comma or a point.

Every row goes through the item, catalogue, people and assignment services, so the import
applies the same rules as the other interfaces. It is all or nothing: if any row is
refused, nothing is saved and the report lists every error with its line number.

Unknown manufacturers, product models (the ``family`` column is then required) and people
are created and reported; product models created this way have no lifespan data, so
their end of life stays undetermined until the catalogue is completed.
"""

import csv
import io
import re
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from django.db import transaction
from django.utils import translation
from django.utils.translation import gettext as _

from gwiriek.equipment.models import (
    AssignmentKind,
    Family,
    Item,
    ItemStatus,
    Manufacturer,
    Person,
    ProductModel,
    RopeType,
)
from gwiriek.equipment.services import assignments, catalog, items, people
from gwiriek.equipment.services._common import today as current_date
from gwiriek.equipment.services.errors import InvalidDataError, ServiceError
from gwiriek.equipment.services.views import ImportedRow, ImportIssue, ImportReport


def _key(text: str) -> str:
    """Normalise a header or a choice: lower case, no accents, words joined by ``_``."""
    decomposed = unicodedata.normalize("NFKD", text)
    plain = "".join(c for c in decomposed if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", "_", plain).strip("_")


#: Canonical columns, in template order, with the other headers they are recognised by.
COLUMNS: dict[str, tuple[str, ...]] = {
    "manufacturer": ("fabricant", "marque", "brand"),
    "model": ("modele", "nom_du_modele", "product_model", "produit"),
    "family": ("famille", "type", "type_d_epi"),
    "serial_number": ("serial", "numero_de_serie", "n_de_serie", "no_de_serie", "n_serie"),
    "lot_number": ("lot", "numero_de_lot", "n_de_lot", "no_de_lot"),
    "label": ("marquage", "marquage_interne", "reference_interne", "identifiant", "internal_label"),
    "manufactured_on": ("date_de_fabrication", "fabrication", "fabrique_le"),
    "purchased_on": ("date_d_achat", "achat", "achete_le"),
    "in_service_on": ("date_de_mise_en_service", "mise_en_service", "en_service_le"),
    "status": ("statut", "etat"),
    "retired_on": ("date_de_rebut", "date_de_mise_au_rebut", "rebute_le"),
    "reason": ("motif", "motif_du_statut", "motif_de_rebut"),
    "rope_diameter_mm": ("diametre", "diametre_mm", "diametre_de_la_corde_mm"),
    "rope_length_m": ("longueur", "longueur_m", "longueur_de_la_corde_m"),
    "rope_type": ("type_de_corde",),
    "rope_terminations": ("terminaisons", "terminaisons_de_la_corde"),
    "person": ("personne", "attributaire", "affecte_a", "utilisateur", "assigned_person"),
    "site": ("chantier", "lieu", "assigned_site"),
    "notes": ("observations", "commentaire", "commentaires", "remarques"),
}

_HEADERS = {_key(alias): name for name, aliases in COLUMNS.items() for alias in (name, *aliases)}

_FAMILY_SYNONYMS = {
    "harnais": Family.HARNESS,
    "longe": Family.LANYARD,
    "mousqueton": Family.CONNECTOR,
    "connecteur": Family.CONNECTOR,
    "descendeur": Family.DESCENDER,
    "bloqueur": Family.ASCENDER,
    "poignee": Family.ASCENDER,
    "antichute": Family.BACKUP,
    "antichute_mobile": Family.BACKUP,
    "corde": Family.ROPE,
    "casque": Family.HELMET,
    "absorbeur": Family.ABSORBER,
    "autre": Family.OTHER,
}

_STATUS_SYNONYMS = {
    "stock": ItemStatus.IN_STOCK,
    "service": ItemStatus.IN_SERVICE,
    "a_surveiller": ItemStatus.WATCH,
    "surveillance": ItemStatus.WATCH,
    "rebut": ItemStatus.RETIRED,
    "rebute": ItemStatus.RETIRED,
    "hors_service": ItemStatus.RETIRED,
}


def _choices(choices: Any, synonyms: Mapping[str, str]) -> dict[str, str]:
    """Map codes, English and French labels and synonyms (normalised) to choice values."""
    found = dict(synonyms)
    for value, label in choices.choices:
        found[_key(value)] = value
        for language in ("en", "fr"):
            with translation.override(language):
                found[_key(str(label))] = value
    return found


def import_template() -> str:
    """Return a CSV file with the canonical header row, separated by semicolons."""
    return ";".join(COLUMNS) + "\n"


class _RowError(Exception):
    def __init__(self, issues: list[tuple[str, str]]) -> None:
        super().__init__(issues)
        self.issues = issues


@dataclass
class _Parsed:
    values: dict[str, Any]
    issues: list[tuple[str, str]]


_DATE_FORMATS = (
    (re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$"), ("y", "m", "d")),
    (re.compile(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$"), ("d", "m", "y")),
    (re.compile(r"^(\d{1,2})[/.-](\d{4})$"), ("m", "y")),
    (re.compile(r"^(\d{4})-(\d{1,2})$"), ("y", "m")),
)


def _date(text: str) -> date:
    for pattern, order in _DATE_FORMATS:
        match = pattern.match(text)
        if match:
            parts = dict(zip(order, (int(g) for g in match.groups()), strict=True))
            return date(parts["y"], parts["m"], parts.get("d", 1))
    raise ValueError(text)


def _decimal(text: str) -> Decimal:
    match = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*(?:mm|m)?\s*", text.lower())
    if not match:
        raise InvalidOperation(text)
    return Decimal(match.group(1).replace(",", "."))


class _RowParser:
    """Turns the raw cells of a row into typed values, collecting every problem."""

    def __init__(self) -> None:
        self.families = _choices(Family, _FAMILY_SYNONYMS)
        self.statuses = _choices(ItemStatus, _STATUS_SYNONYMS)

    def parse(self, cells: dict[str, str]) -> _Parsed:
        values: dict[str, Any] = {}
        issues: list[tuple[str, str]] = []

        def convert(column: str, func: Callable[[str], Any], message: str) -> None:
            text = cells.get(column, "")
            if not text:
                return
            try:
                values[column] = func(text)
            except (ValueError, InvalidOperation):
                issues.append((column, message % {"value": text}))

        for column in ("manufactured_on", "purchased_on", "in_service_on", "retired_on"):
            convert(
                column,
                _date,
                _("%(value)s is not a date (YYYY-MM-DD, DD/MM/YYYY or MM/YYYY)."),
            )
        for column in ("rope_diameter_mm", "rope_length_m"):
            convert(column, _decimal, _("%(value)s is not a number."))
        convert("family", lambda t: self.families[_key(t)], _("Unknown family %(value)s."))
        convert("status", lambda t: self.statuses[_key(t)], _("Unknown status: %(value)s."))
        convert(
            "rope_type",
            lambda t: RopeType(_key(t).removeprefix("type_").upper()).value,
            _("The rope type must be A or B, not %(value)s."),
        )
        for column in ("manufacturer", "model"):
            if not cells.get(column):
                issues.append((column, _("This column is required.")))
        if cells.get("person") and cells.get("site"):
            issues.append(("site", _("Give a person or a site, not both.")))
        if "retired_on" in values and values.get("status") != ItemStatus.RETIRED:
            issues.append(("retired_on", _("A retirement date needs the status retired.")))
        for column in (
            "manufacturer",
            "model",
            "serial_number",
            "lot_number",
            "label",
            "reason",
            "rope_terminations",
            "person",
            "site",
            "notes",
        ):
            values[column] = cells.get(column, "")
        return _Parsed(values, issues)


def _decode(content: bytes | str) -> tuple[str, str]:
    if isinstance(content, str):
        return content.removeprefix("﻿"), "text"
    try:
        return content.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        return content.decode("cp1252", errors="replace"), "cp1252"


def _delimiter(text: str) -> str:
    header = text.split("\n", 1)[0]
    return max((";", ",", "\t"), key=header.count)


class _Importer:
    def __init__(self, *, actor: str, create_catalog: bool, skip_existing: bool) -> None:
        self.actor = actor
        self.create_catalog = create_catalog
        self.skip_existing = skip_existing
        self.created_manufacturers: list[str] = []
        self.created_models: list[str] = []
        self.created_people: list[str] = []

    def product_model(self, values: dict[str, Any], pending: dict[str, list[str]]) -> int:
        name, model = values["manufacturer"], values["model"]
        manufacturer = Manufacturer.objects.filter(name__iexact=name).first()
        if manufacturer is None:
            if not self.create_catalog:
                raise _RowError(
                    [("manufacturer", _("Unknown manufacturer %(name)s.") % {"name": name})]
                )
            manufacturer_id = catalog.create_manufacturer(name).id
            pending["manufacturers"].append(name)
        else:
            manufacturer_id = manufacturer.pk
            found = ProductModel.objects.filter(
                manufacturer=manufacturer, name__iexact=model
            ).first()
            if found is not None:
                if values.get("family") and values["family"] != found.family:
                    raise _RowError(
                        [
                            (
                                "family",
                                _("The model %(model)s is in the family %(family)s.")
                                % {"model": found, "family": found.get_family_display()},
                            )
                        ]
                    )
                return found.pk
        if not self.create_catalog:
            raise _RowError([("model", _("Unknown product model %(name)s.") % {"name": model})])
        if not values.get("family"):
            raise _RowError(
                [
                    (
                        "family",
                        _("The family is required to add the model %(name)s.") % {"name": model},
                    )
                ]
            )
        created = catalog.create_product_model(
            manufacturer=manufacturer_id, name=model, family=values["family"]
        )
        pending["models"].append(f"{created.manufacturer} {created.name}")
        return created.id

    def person(self, full_name: str, pending: dict[str, list[str]]) -> int:
        wanted = _key(full_name)
        for person in Person.objects.all():
            if wanted in (
                _key(f"{person.first_name} {person.last_name}"),
                _key(f"{person.last_name} {person.first_name}"),
            ):
                return person.pk
        first, _sep, last = full_name.strip().partition(" ")
        if not last.strip():
            raise _RowError(
                [("person", _("Give the first and last name of %(name)s.") % {"name": full_name})]
            )
        created = people.create_person(first, last)
        pending["people"].append(f"{created.first_name} {created.last_name}")
        return created.id

    def existing(self, product_model_id: int, values: dict[str, Any]) -> Item | None:
        if values["serial_number"]:
            found = Item.objects.filter(
                product_model_id=product_model_id, serial_number__iexact=values["serial_number"]
            ).first()
            if found:
                return found
        if values["label"]:
            return Item.objects.filter(label__iexact=values["label"]).first()
        return None

    def row(self, line: int, values: dict[str, Any]) -> tuple[str, ImportedRow]:
        pending: dict[str, list[str]] = {"manufacturers": [], "models": [], "people": []}
        product_model_id = self.product_model(values, pending)
        found = self.existing(product_model_id, values)
        if found is not None:
            if not self.skip_existing:
                raise _RowError(
                    [("", _("This item already exists (id %(id)s).") % {"id": found.pk})]
                )
            return "skipped", ImportedRow(
                line, found.pk, found.label, found.serial_number, found.lot_number
            )
        status = values.get("status", ItemStatus.IN_STOCK)
        detail = items.create_item(
            product_model_id=product_model_id,
            actor=self.actor,
            serial_number=values["serial_number"],
            lot_number=values["lot_number"],
            label=values["label"],
            manufactured_on=values.get("manufactured_on"),
            purchased_on=values.get("purchased_on"),
            in_service_on=values.get("in_service_on"),
            status=ItemStatus.IN_STOCK if status == ItemStatus.RETIRED else status,
            rope_diameter_mm=values.get("rope_diameter_mm"),
            rope_length_m=values.get("rope_length_m"),
            rope_type=values.get("rope_type", ""),
            rope_terminations=values["rope_terminations"],
            notes=values["notes"],
        )
        ref = f"id:{detail.id}"
        if values["person"] or values["site"]:
            started = values.get("in_service_on") or current_date()
            if values["person"]:
                assignments.assign_item(
                    ref,
                    AssignmentKind.PERSON,
                    actor=self.actor,
                    person_id=self.person(values["person"], pending),
                    started_on=started,
                )
            else:
                assignments.assign_item(
                    ref,
                    AssignmentKind.SITE,
                    actor=self.actor,
                    location=values["site"],
                    started_on=started,
                )
        if status == ItemStatus.RETIRED:
            items.change_status(
                ref,
                ItemStatus.RETIRED,
                actor=self.actor,
                reason=values["reason"] or _("Retired before the import"),
                on=values.get("retired_on"),
            )
        self.created_manufacturers += pending["manufacturers"]
        self.created_models += pending["models"]
        self.created_people += pending["people"]
        return "created", ImportedRow(
            line, detail.id, detail.label, detail.serial_number, detail.lot_number
        )


def _issues_from(exc: ServiceError) -> list[tuple[str, str]]:
    fields = exc.details.get("fields")
    if not fields:
        return [("", exc.message)]
    return [
        ("" if field == "__all__" else field, message)
        for field, messages in fields.items()
        for message in messages
    ]


def import_items_csv(
    content: bytes | str,
    *,
    actor: str,
    dry_run: bool = False,
    create_catalog: bool = True,
    skip_existing: bool = False,
) -> ImportReport:
    """Import items from a CSV file, all or nothing.

    Args:
        content: The file, as bytes (UTF-8 or Windows-1252) or text.
        actor: Who imports, recorded in the audit log.
        dry_run: Check every row and report, but save nothing.
        create_catalog: Create unknown manufacturers and product models; otherwise they are
            errors.
        skip_existing: Skip rows matching an existing item (same model and serial number,
            or same internal label) instead of reporting them as errors.

    Returns:
        The report; ``applied`` tells whether the items were saved.

    Raises:
        InvalidDataError: If the file is empty, has no recognised column, or a column is
            given twice.
    """
    text, encoding = _decode(content)
    if not text.strip():
        raise InvalidDataError(_("The file is empty."))
    delimiter = _delimiter(text)
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    header = next(reader)
    columns: list[str | None] = []
    ignored = []
    for cell in header:
        name = _HEADERS.get(_key(cell))
        if name is None and cell.strip():
            ignored.append(cell.strip())
        if name is not None and name in columns:
            raise InvalidDataError(_("The column %(name)s is given twice.") % {"name": cell})
        columns.append(name)
    if not any(columns):
        raise InvalidDataError(
            _("No recognised column; start from the template (gwiriek import --template)."),
            {"columns": list(COLUMNS)},
        )

    parser = _RowParser()
    importer = _Importer(actor=actor, create_catalog=create_catalog, skip_existing=skip_existing)
    created: list[ImportedRow] = []
    skipped: list[ImportedRow] = []
    errors: list[ImportIssue] = []
    rows = 0
    with transaction.atomic():
        for raw in reader:
            line = reader.line_num
            cells = {
                name: value.strip()
                for name, value in zip(columns, raw, strict=False)
                if name is not None
            }
            if not any(cells.values()):
                continue
            rows += 1
            parsed = parser.parse(cells)
            if parsed.issues:
                errors += [ImportIssue(line, c, m) for c, m in parsed.issues]
                continue
            try:
                with transaction.atomic():
                    outcome, result = importer.row(line, parsed.values)
            except _RowError as exc:
                errors += [ImportIssue(line, c, m) for c, m in exc.issues]
                continue
            except ServiceError as exc:
                errors += [ImportIssue(line, c, m) for c, m in _issues_from(exc)]
                continue
            (created if outcome == "created" else skipped).append(result)
        applied = not dry_run and not errors
        if not applied:
            transaction.set_rollback(True)

    if not applied:
        created = [
            ImportedRow(r.line, None, r.label, r.serial_number, r.lot_number) for r in created
        ]
    return ImportReport(
        applied=applied,
        dry_run=dry_run,
        encoding=encoding,
        delimiter=delimiter,
        rows=rows,
        created=created,
        skipped=skipped,
        errors=errors,
        ignored_columns=ignored,
        created_manufacturers=importer.created_manufacturers,
        created_product_models=importer.created_models,
        created_people=importer.created_people,
    )
