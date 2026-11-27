"""Safety register: service, CSV and PDF renderings, CLI and admin."""

import csv
import io
import json
import re

import pytest
from django.urls import reverse

from gwiriek.cli import EXIT_ERROR, EXIT_OK, EXIT_USAGE, main
from gwiriek.equipment.services import assignments, inspections, items, register
from gwiriek.equipment.services.errors import InvalidDataError, NotFoundError
from gwiriek.equipment.services.register_pdf import register_pdf


@pytest.fixture
def fleet(harness_model, rope_model, make_item, inspector, person, months_ago, all_ok):
    """A harness inspected twice, a rope never inspected, an item retired 6 years ago."""
    harness = make_item(
        harness_model,
        label="H-1",
        serial_number="21A0001",
        manufactured_on=months_ago(30),
        purchased_on=months_ago(26),
        in_service_on=months_ago(25),
        status="in_service",
    )
    assignments.assign_item("H-1", "person", actor="test", person_id=person.id)
    inspections.record_inspection(
        "H-1",
        inspector_id=inspector.id,
        decision="valid",
        results=all_ok(harness_model),
        actor="test",
        inspected_on=months_ago(13),
    )
    inspections.record_inspection(
        "H-1",
        inspector_id=inspector.id,
        decision="watch",
        results=all_ok(harness_model),
        comment="Usure légère des sangles",
        actor="test",
        inspected_on=months_ago(1),
    )
    rope = make_item(
        rope_model,
        label="R-1",
        manufactured_on=months_ago(12),
        purchased_on=months_ago(2),
        rope_diameter_mm=10.5,
        rope_length_m=60,
        rope_type="A",
        rope_terminations="1 œil cousu",
    )
    old = make_item(harness_model, label="H-OLD", manufactured_on=months_ago(100))
    items.change_status("H-OLD", "retired", actor="test", reason="Chute", on=months_ago(12 * 6))
    return harness, rope, old


def labels(reg):
    return [e.item.label for e in reg.entries]


# --- Service --------------------------------------------------------------------------------


def test_register_lists_life_records(fleet, settings, person, harness_model):
    settings.GWIRIEK_COMPANY_NAME = "Cordes de l'Ouest"
    settings.GWIRIEK_COMPANY_DETAILS = "Brest"
    reg = register.safety_register()

    assert reg.company_name == "Cordes de l'Ouest"
    assert reg.company_details == "Brest"
    assert reg.retention_years == 5
    assert "notice" in reg.disclaimer or "instructions" in reg.disclaimer
    assert sorted(labels(reg)) == ["H-1", "R-1"]  # retired 6 years ago: past retention

    harness = next(e for e in reg.entries if e.item.label == "H-1")
    assert harness.standards == ["EN 358", "EN 361"]
    assert harness.manufacturer_contact == "https://www.petzl.com"
    current = harness.item.current_assignment
    assert current is not None
    assert current.person == "Yann Le Gall"
    assert [i.decision for i in harness.item.inspections] == ["watch", "valid"]
    assert harness.retirement_reason == ""


def test_retention_of_retired_items(fleet):
    assert "H-OLD" in labels(register.safety_register(include_old_retired=True))
    selected = register.safety_register(item_refs=["H-OLD"])
    assert labels(selected) == ["H-OLD"]
    assert selected.entries[0].retirement_reason == "Chute"


def test_recently_retired_item_is_kept(harness_model, make_item, months_ago):
    make_item(harness_model, label="H-2", manufactured_on=months_ago(50))
    items.change_status("H-2", "retired", actor="test", reason="Usure", on=months_ago(12 * 4))
    assert labels(register.safety_register()) == ["H-2"]


def test_campaign_keeps_items_and_inspections_of_the_period(fleet, months_ago):
    reg = register.safety_register(inspected_from=months_ago(2))
    [entry] = reg.entries
    assert entry.item.label == "H-1"
    assert [i.decision for i in entry.item.inspections] == ["watch"]
    assert reg.inspected_from == months_ago(2)

    reg = register.safety_register(inspected_until=months_ago(12))
    assert [i.decision for i in reg.entries[0].item.inspections] == ["valid"]


def test_filters_and_errors(fleet, today, months_ago):
    assert labels(register.safety_register(family="rope")) == ["R-1"]
    assert labels(register.safety_register(item_ids=[fleet[1].id])) == ["R-1"]
    with pytest.raises(InvalidDataError):
        register.safety_register(family="parachute")
    with pytest.raises(InvalidDataError):
        register.safety_register(inspected_from=today, inspected_until=months_ago(1))
    with pytest.raises(NotFoundError):
        register.safety_register(item_refs=["nope"])


def test_query_count_does_not_grow_with_items(
    harness_model, make_item, inspector, all_ok, months_ago, django_assert_max_num_queries
):
    for n in range(6):
        make_item(harness_model, label=f"H-{n}", manufactured_on=months_ago(12))
        inspections.record_inspection(
            f"H-{n}",
            inspector_id=inspector.id,
            decision="valid",
            results=all_ok(harness_model),
            actor="test",
        )
    with django_assert_max_num_queries(8):
        reg = register.safety_register()
    assert len(reg.entries) == 6


# --- CSV and PDF ----------------------------------------------------------------------------


def read_csv(text):
    return list(csv.reader(io.StringIO(text), delimiter=";"))


def test_csv_has_one_row_per_inspection(fleet, settings):
    settings.GWIRIEK_COMPANY_NAME = "Cordes de l'Ouest"
    header, *rows = read_csv(register.register_csv(register.safety_register()))
    assert header[0] == "Entreprise"
    eol_column = next(h for h in header if h.startswith("Fin de vie"))
    assert "indicati" in eol_column

    harness_rows = [r for r in rows if r[2] == "H-1"]
    assert len(harness_rows) == 2
    decision = header.index("Décision")
    assert [r[decision] for r in harness_rows] == ["Valide", "Valide, à surveiller"]
    assert harness_rows[1][header.index("Observations")] == "Usure légère des sangles"
    assert {r[0] for r in rows} == {"Cordes de l'Ouest"}

    [rope_row] = [r for r in rows if r[2] == "R-1"]
    assert rope_row[header.index("Date de vérification")] == ""
    assert rope_row[header.index("Diamètre de la corde (mm)")] == "10,5"  # French decimals
    assert rope_row[header.index("Terminaisons de la corde")] == "1 œil cousu"


def test_csv_lists_failed_points(harness_model, make_item, inspector, months_ago):
    make_item(harness_model, label="H-9", manufactured_on=months_ago(12))
    inspections.record_inspection(
        "H-9",
        inspector_id=inspector.id,
        decision="quarantine",
        results={"Sangles": "nok", "Coutures": "ok"},
        comment="Sangle coupée",
        actor="test",
    )
    header, row = read_csv(register.register_csv(register.safety_register()))
    assert row[header.index("Points non conformes")] == "Sangles"


def pdf_pages(content: bytes) -> int:
    return len(re.findall(rb"/Type /Page\b", content))


def test_pdf_has_a_cover_and_one_page_per_item(fleet):
    content = register_pdf(register.safety_register())
    assert content.startswith(b"%PDF")
    assert pdf_pages(content) >= 3


def test_pdf_of_an_empty_register(db):
    content = register_pdf(register.safety_register())
    assert pdf_pages(content) == 1


# --- CLI ------------------------------------------------------------------------------------


def run(capsys, *argv):
    code = main(list(argv))
    out, err = capsys.readouterr()
    return code, out, err


def test_cli_csv_on_stdout(capsys, fleet):
    code, out, _err = run(capsys, "register")
    assert code == EXIT_OK
    header, *rows = read_csv(out)
    assert header[0] == "Entreprise"
    assert len(rows) == 3


def test_cli_pdf_to_file(capsys, fleet, tmp_path):
    target = tmp_path / "registre.pdf"
    code, _out, err = run(capsys, "registre", "--format", "pdf", "-o", str(target), "--item", "H-1")
    assert code == EXIT_OK
    assert target.read_bytes().startswith(b"%PDF")
    assert "1" in err


def test_cli_refuses_pdf_on_a_terminal(capsys, fleet, monkeypatch):
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    code, _out, err = run(capsys, "register", "--format", "pdf")
    assert code == EXIT_USAGE
    assert "--output" in err


def test_cli_json_and_errors(capsys, fleet, months_ago):
    code, out, _err = run(capsys, "register", "--json", "--since", months_ago(2).isoformat())
    assert code == EXIT_OK
    data = json.loads(out)
    assert [e["item"]["label"] for e in data["entries"]] == ["H-1"]
    assert data["retention_years"] == 5

    code, _out, err = run(capsys, "register", "--item", "nope")
    assert code == EXIT_ERROR
    assert "nope" in err


# --- Admin ----------------------------------------------------------------------------------


def test_admin_actions_export_the_selection(admin_client, fleet):
    harness, rope, _old = fleet
    url = reverse("admin:equipment_item_changelist")
    response = admin_client.post(
        url, {"action": "export_register_csv", "_selected_action": [rope.id]}
    )
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/csv")
    _header, *rows = read_csv(response.content.decode())
    assert [r[2] for r in rows] == ["R-1"]

    response = admin_client.post(
        url, {"action": "export_register_pdf", "_selected_action": [harness.id, rope.id]}
    )
    assert response["Content-Type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")


def test_admin_life_record(admin_client, client, fleet, django_user_model):
    harness = fleet[0]
    change = admin_client.get(reverse("admin:equipment_item_change", args=[harness.id]))
    url = reverse("admin:equipment_item_life_record", args=[harness.id])
    assert url in change.content.decode()

    response = admin_client.get(url)
    assert response["Content-Type"] == "application/pdf"
    assert f"fiche-de-vie-{harness.id}.pdf" in response["Content-Disposition"]
    assert (
        admin_client.get(reverse("admin:equipment_item_life_record", args=[99999])).status_code
        == 404
    )

    staff = django_user_model.objects.create_user("staff", password="x", is_staff=True)
    client.force_login(staff)
    assert client.get(url).status_code == 403  # no view permission on items
