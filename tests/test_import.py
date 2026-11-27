"""CSV import of items: parsing, rules, all-or-nothing, CLI and admin."""

import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from gwiriek.cli import EXIT_ERROR, EXIT_OK, EXIT_USAGE, main
from gwiriek.equipment.models import (
    Assignment,
    Item,
    Manufacturer,
    Person,
    ProductModel,
    StatusChange,
)
from gwiriek.equipment.services import importer
from gwiriek.equipment.services.errors import InvalidDataError

FRENCH = (
    "Fabricant;Modèle;Famille;N° de série;Marquage;Date de fabrication;"
    "Date de mise en service;Statut;Personne;Diamètre;Longueur;Type de corde;Remarques\n"
    "Petzl;AVAO BOD FAST;harnais;IMP-001;I-01;03/2023;01/06/2023;en service;"
    "Yann Le Gall;;;;\n"
    "Beal;Spelenium 9.5;corde;IMP-002;I-02;2024-01-15;;stock;;9,5;50 m;A;Neuve\n"
)


def run_import(text, **kwargs):
    kwargs.setdefault("actor", "test")
    return importer.import_items_csv(text, **kwargs)


def test_template_lists_the_canonical_columns():
    header = importer.import_template().strip().split(";")
    assert header[:3] == ["manufacturer", "model", "family"]
    assert header == list(importer.COLUMNS)


def test_import_french_spreadsheet_in_windows_1252(harness_model, person, today):
    report = run_import(FRENCH.encode("cp1252"))

    assert report.applied
    assert report.encoding == "cp1252"
    assert report.delimiter == ";"
    assert report.rows == 2
    assert [r.label for r in report.created] == ["I-01", "I-02"]
    assert all(r.item_id for r in report.created)
    assert report.created_manufacturers == ["Beal"]
    assert report.created_product_models == ["Beal Spelenium 9.5"]
    assert report.created_people == []  # Yann Le Gall exists

    harness = Item.objects.get(label="I-01")
    assert harness.product_model_id == harness_model.id
    assert str(harness.manufactured_on) == "2023-03-01"
    assert harness.status == "in_service"
    assignment = Assignment.objects.get(item=harness, ended_on__isnull=True)
    assert assignment.person_id == person.id
    assert str(assignment.started_on) == "2023-06-01"

    rope = Item.objects.get(label="I-02")
    assert str(rope.rope_diameter_mm) == "9.5"
    assert str(rope.rope_length_m) == "50.0"
    assert rope.rope_type == "A"
    assert rope.notes == "Neuve"
    assert rope.product_model.family == "rope"
    assert StatusChange.objects.filter(item=rope, actor="test").exists()


def test_comma_separated_utf8_with_bom_and_english_headers(harness_model):
    text = "﻿manufacturer,model,serial_number,status\npetzl,avao bod fast,X-1,in_stock\n"
    report = run_import(text.encode("utf-8"))
    assert report.applied
    assert report.encoding == "utf-8"
    assert report.delimiter == ","
    assert Item.objects.get(serial_number="X-1").product_model_id == harness_model.id


def test_all_or_nothing(harness_model):
    text = (
        "manufacturer;model;serial_number;manufactured_on\n"
        "Petzl;AVAO BOD FAST;OK-1;2024-01-01\n"
        "Petzl;AVAO BOD FAST;KO-1;demain\n"
        "Petzl;Inconnu;KO-2;\n"
    )
    report = run_import(text)
    assert not report.applied
    assert [(e.line, e.column) for e in report.errors] == [
        (3, "manufactured_on"),
        (4, "family"),
    ]
    assert report.created[0].item_id is None
    assert not Item.objects.exists()
    assert not ProductModel.objects.filter(name="Inconnu").exists()


def test_service_rules_apply(harness_model, months_ago):
    text = (
        "manufacturer;model;serial_number;manufactured_on;status;person;site\n"
        f"Petzl;AVAO BOD FAST;A-1;{months_ago(1).isoformat()};in_service;;\n"
        "Petzl;AVAO BOD FAST;;;;;\n"
        "Petzl;AVAO BOD FAST;A-3;;;Yann;\n"
        "Petzl;AVAO BOD FAST;A-4;;;Yann Le Gall;Brest\n"
        ";;A-5;;;;\n"
    )
    report = run_import(text)
    issues = {(e.line, e.column) for e in report.errors}
    assert (2, "in_service_on") in issues  # in use without a service date
    assert (3, "serial_number") in issues  # neither serial nor lot
    assert (4, "person") in issues  # first and last name needed
    assert (5, "site") in issues  # person and site
    assert {(6, "manufacturer"), (6, "model")} <= issues
    assert not report.applied


def test_new_people_and_sites(harness_model):
    text = (
        "manufacturer;model;serial_number;person;site\n"
        "Petzl;AVAO BOD FAST;P-1;Anna Le Bihan;\n"
        "Petzl;AVAO BOD FAST;P-2;;Pont de Recouvrance\n"
    )
    report = run_import(text)
    assert report.applied
    assert report.created_people == ["Anna Le Bihan"]
    assert Person.objects.get(last_name="Le Bihan").first_name == "Anna"
    site = Assignment.objects.get(item__serial_number="P-2")
    assert site.kind == "site"
    assert site.location == "Pont de Recouvrance"


def test_retired_items_keep_their_date_and_reason(harness_model, months_ago):
    retired_on = months_ago(30).isoformat()
    text = (
        "manufacturer;model;serial_number;manufactured_on;status;retired_on;reason\n"
        f"Petzl;AVAO BOD FAST;R-1;{months_ago(60).isoformat()};rebuté;{retired_on};Chute\n"
    )
    assert run_import(text).applied
    item = Item.objects.get(serial_number="R-1")
    assert item.status == "retired"
    assert str(item.retired_on) == retired_on
    assert [c.reason for c in item.status_changes.all()][-1] == "Chute"


def test_retired_on_needs_the_retired_status(harness_model):
    text = "manufacturer;model;serial_number;retired_on\nPetzl;AVAO BOD FAST;R-2;2024-01-01\n"
    [error] = run_import(text).errors
    assert error.column == "retired_on"


def test_existing_items(harness_model, make_item):
    make_item(harness_model, serial_number="E-1")
    text = "manufacturer;model;serial_number\nPetzl;AVAO BOD FAST;e-1\nPetzl;AVAO BOD FAST;E-2\n"
    refused = run_import(text)
    assert not refused.applied
    assert refused.errors[0].line == 2

    report = run_import(text, skip_existing=True)
    assert report.applied
    assert [r.serial_number for r in report.skipped] == ["E-1"]
    assert [r.serial_number for r in report.created] == ["E-2"]


def test_without_catalogue_creation(db):
    text = "manufacturer;model;family;serial_number\nPetzl;AVAO;harness;C-1\n"
    report = run_import(text, create_catalog=False)
    assert [e.column for e in report.errors] == ["manufacturer"]
    assert not Manufacturer.objects.exists()


def test_family_must_match_the_existing_model(harness_model):
    text = "manufacturer;model;family;serial_number\nPetzl;AVAO BOD FAST;corde;F-1\n"
    [error] = run_import(text).errors
    assert error.column == "family"


def test_dry_run_saves_nothing(harness_model):
    report = run_import(FRENCH, dry_run=True)
    assert not report.applied
    assert report.dry_run
    assert not report.errors
    assert len(report.created) == 2
    assert not Item.objects.exists()
    assert not Manufacturer.objects.filter(name="Beal").exists()


def test_ignored_columns_and_blank_rows(harness_model):
    text = "manufacturer;model;serial_number;Couleur\n;;;\nPetzl;AVAO BOD FAST;B-1;rouge\n"
    report = run_import(text)
    assert report.applied
    assert report.rows == 1
    assert report.ignored_columns == ["Couleur"]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "empty"),
        ("foo;bar\n1;2\n", "template"),
        ("manufacturer;fabricant\nPetzl;Petzl\n", "twice"),
    ],
)
def test_unusable_files(db, text, message):
    with pytest.raises(InvalidDataError):
        run_import(text)


def test_dates_and_numbers():
    assert str(importer._date("2024-06-01")) == "2024-06-01"
    assert str(importer._date("1/6/2024")) == "2024-06-01"
    assert str(importer._date("01.06.2024")) == "2024-06-01"
    assert str(importer._date("06/2024")) == "2024-06-01"
    assert str(importer._date("2024-06")) == "2024-06-01"
    with pytest.raises(ValueError):  # noqa: PT011
        importer._date("32/01/2024")
    assert str(importer._decimal("10,5 mm")) == "10.5"
    assert str(importer._decimal("60")) == "60"


# --- CLI ------------------------------------------------------------------------------------


def run(capsys, *argv):
    code = main(list(argv))
    out, err = capsys.readouterr()
    return code, out, err


def test_cli_template(capsys):
    code, out, _err = run(capsys, "import", "--template")
    assert code == EXIT_OK
    assert out.startswith("manufacturer;model;family;")


def test_cli_import_and_dry_run(capsys, harness_model, person, tmp_path):
    path = tmp_path / "parc.csv"
    path.write_bytes(FRENCH.encode("cp1252"))
    code, out, _err = run(capsys, "import", str(path), "--dry-run")
    assert code == EXIT_OK
    assert "2" in out
    assert not Item.objects.exists()

    code, out, _err = run(capsys, "import", str(path), "--json", "--actor", "cli:moi")
    assert code == EXIT_OK
    assert json.loads(out)["applied"] is True
    assert StatusChange.objects.filter(actor="cli:moi").count() >= 2


def test_cli_reports_errors(capsys, harness_model, tmp_path):
    path = tmp_path / "parc.csv"
    path.write_text("manufacturer;model;serial_number\nPetzl;Inconnu;Z-1\n", encoding="utf-8")
    code, out, _err = run(capsys, "import", str(path))
    assert code == EXIT_ERROR
    assert "2" in out
    assert "family" in out


def test_cli_needs_a_file(capsys, db):
    code, _out, err = run(capsys, "import")
    assert code == EXIT_USAGE
    assert "--template" in err


# --- Admin ----------------------------------------------------------------------------------


def test_admin_import_page(admin_client, harness_model, person):
    changelist = admin_client.get(reverse("admin:equipment_item_changelist"))
    url = reverse("admin:equipment_item_import")
    assert url in changelist.content.decode()
    assert admin_client.get(url).status_code == 200

    template = admin_client.get(reverse("admin:equipment_item_import_template"))
    assert template.content.decode().startswith("manufacturer;")

    upload = SimpleUploadedFile("parc.csv", FRENCH.encode("cp1252"))
    response = admin_client.post(url, {"file": upload, "dry_run": "on"})
    assert response.status_code == 200
    assert response.context["report"].dry_run
    assert not Item.objects.exists()

    upload = SimpleUploadedFile("parc.csv", FRENCH.encode("cp1252"))
    response = admin_client.post(url, {"file": upload})
    assert response.context["report"].applied
    assert Item.objects.count() == 2


def test_admin_import_errors_and_permissions(admin_client, client, db, django_user_model):
    url = reverse("admin:equipment_item_import")
    upload = SimpleUploadedFile("vide.csv", b"")
    response = admin_client.post(url, {"file": upload})
    assert response.status_code == 200
    assert response.context["form"].errors["file"]

    staff = django_user_model.objects.create_user("staff", password="x", is_staff=True)
    client.force_login(staff)
    assert client.get(url).status_code == 403
