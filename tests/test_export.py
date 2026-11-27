"""Full export: JSON document, ZIP archive with files, CLI and admin."""

import io
import json
import zipfile

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.urls import reverse

from gwiriek.cli import EXIT_OK, EXIT_USAGE, main
from gwiriek.equipment.models import Attachment, Item
from gwiriek.equipment.services import export, inspections, inspectors, items, people


@pytest.fixture
def instance(harness_model, rope_model, make_item, external_inspector, all_ok, months_ago):
    """Items with an attachment, an external report and an authorization document."""
    people.create_person("Gwenn", "Kerjean", notes="Chef d'équipe")
    harness = make_item(harness_model, label="H-1", manufactured_on=months_ago(24))
    Attachment.objects.create(
        item=Item.objects.get(pk=harness.id),
        file=ContentFile(b"invoice", name="facture.pdf"),
        description="Facture",
    )
    inspections.record_inspection(
        "H-1",
        inspector_id=external_inspector.id,
        decision="valid",
        results=all_ok(harness_model),
        actor="test",
        report=ContentFile(b"%PDF report", name="rapport.pdf"),
    )
    make_item(rope_model, label="R-1", manufactured_on=months_ago(12))
    items.change_status("R-1", "retired", actor="test", reason="Coupée")
    inspectors.create_inspector(
        kind="external",
        name="Anna Le Bihan",
        authorized_on=months_ago(1),
        authorization_document=ContentFile(b"%PDF auth", name="habilitation.pdf"),
        families=["rope"],
    )
    return harness


def test_export_holds_every_record(instance, settings):
    settings.GWIRIEK_COMPANY_NAME = "Cordes de l'Ouest"
    data = export.export_data()

    assert data.format == "gwiriek-export"
    assert data.format_version == 1
    assert data.company_name == "Cordes de l'Ouest"
    assert data.disclaimer
    assert {s.code for s in data.standards} == {"EN 358", "EN 361"}
    assert [m.name for m in data.manufacturers] == ["Petzl", "Beal"]
    assert {pm.name for pm in data.product_models} == {"AVAO BOD FAST", "ERGO 12.5 mm"}
    assert [p.notes for p in data.people if p.last_name == "Kerjean"] == ["Chef d'équipe"]
    assert len(data.inspectors) == 2

    by_label = {i.label: i for i in data.items}
    assert set(by_label) == {"H-1", "R-1"}  # retired items are exported too
    harness = by_label["H-1"]
    [attachment] = harness.attachments
    assert attachment.description == "Facture"
    [inspection] = harness.inspections
    assert inspection.report.startswith("inspections/")
    assert [c.to_status for c in by_label["R-1"].status_history][-1] == "retired"

    assert len(data.files) == 3
    assert attachment.file in data.files
    assert inspection.report in data.files
    assert any(f.startswith("inspectors/") for f in data.files)


def test_export_json_is_valid(instance):
    document = json.loads(export.export_json(export.export_data()))
    assert document["format"] == "gwiriek-export"
    assert document["items"][0]["product_model_id"] == document["product_models"][0]["id"]


def test_export_of_an_empty_instance(db):
    data = export.export_data()
    assert data.items == []
    assert data.files == []


def test_archive_holds_the_files(instance):
    data = export.export_data()
    buffer = io.BytesIO()
    assert export.write_archive(data, buffer) == []
    with zipfile.ZipFile(buffer) as archive:
        names = set(archive.namelist())
        assert "export.json" in names
        assert {f"files/{f}" for f in data.files} <= names
        assert "missing-files.txt" not in names
        report = next(f for f in data.files if f.startswith("inspections/"))
        assert archive.read(f"files/{report}") == b"%PDF report"
        assert json.loads(archive.read("export.json"))["format_version"] == 1


def test_archive_lists_missing_files(instance):
    data = export.export_data()
    lost = next(f for f in data.files if f.startswith("items/"))
    default_storage.delete(lost)
    buffer = io.BytesIO()
    assert export.write_archive(data, buffer) == [lost]
    with zipfile.ZipFile(buffer) as archive:
        assert archive.read("missing-files.txt").decode() == lost + "\n"
        assert f"files/{lost}" not in archive.namelist()


def test_query_count_does_not_grow_with_items(
    harness_model, make_item, months_ago, django_assert_max_num_queries
):
    for n in range(5):
        make_item(harness_model, label=f"H-{n}", manufactured_on=months_ago(12))
    with django_assert_max_num_queries(14):
        data = export.export_data()
    assert len(data.items) == 5


def test_get_item_lists_attachments(instance):
    detail = items.get_item("H-1")
    assert [a.description for a in detail.attachments] == ["Facture"]


# --- CLI ------------------------------------------------------------------------------------


def run(capsys, *argv):
    code = main(list(argv))
    out, err = capsys.readouterr()
    return code, out, err


def test_cli_json_on_stdout(capsys, instance):
    code, out, _err = run(capsys, "export")
    assert code == EXIT_OK
    assert len(json.loads(out)["items"]) == 2


def test_cli_json_to_file(capsys, instance, tmp_path):
    target = tmp_path / "export.json"
    code, _out, err = run(capsys, "export", "-o", str(target))
    assert code == EXIT_OK
    assert json.loads(target.read_text(encoding="utf-8"))["format"] == "gwiriek-export"
    assert str(target) in err


def test_cli_archive(capsys, instance, tmp_path):
    target = tmp_path / "export.zip"
    code, _out, err = run(capsys, "export", "--archive", "-o", str(target))
    assert code == EXIT_OK
    with zipfile.ZipFile(target) as archive:
        assert len([n for n in archive.namelist() if n.startswith("files/")]) == 3
    assert "3" in err


def test_cli_refuses_archive_on_a_terminal(capsys, db, monkeypatch):
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    code, _out, err = run(capsys, "export", "--archive")
    assert code == EXIT_USAGE
    assert "--output" in err


# --- Admin ----------------------------------------------------------------------------------


def test_admin_export_for_superusers(admin_client, client, instance, django_user_model):
    url = reverse("gwiriek_export")
    assert url in admin_client.get(reverse("admin:index")).content.decode()

    response = admin_client.get(url)
    assert response.status_code == 200
    assert response["Content-Type"] == "application/zip"
    assert "gwiriek-export-" in response["Content-Disposition"]
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert "export.json" in archive.namelist()

    staff = django_user_model.objects.create_user("staff", password="x", is_staff=True)
    client.force_login(staff)
    assert url not in client.get(reverse("admin:index")).content.decode()
    assert client.get(url).status_code == 403
