"""Field pages, inspector signature and QR labels (step 4a)."""

import base64
import csv
import io
import re

import pytest
from django.urls import reverse
from PIL import Image

from gwiriek.cli import EXIT_OK, EXIT_USAGE, main
from gwiriek.equipment.models import Inspection, Item
from gwiriek.equipment.services import export, inspections, items, labels, register
from gwiriek.equipment.services.errors import InvalidDataError, OperationNotAllowedError
from gwiriek.equipment.services.register_pdf import register_pdf


def png_bytes(width: int = 200, height: int = 80) -> bytes:
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    for x in range(10, width - 10):
        image.putpixel((x, height // 2), (0, 0, 0, 255))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def data_url(data: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(data).decode()


def pdf_pages(content: bytes) -> int:
    return len(re.findall(rb"/Type /Page\b", content))


@pytest.fixture
def item(harness_model, make_item, months_ago):
    return make_item(harness_model, label="H-1", manufactured_on=months_ago(12))


def record(item, inspector, all_ok, **kwargs):
    return inspections.record_inspection(
        item.id,
        inspector_id=inspector.id,
        decision="valid",
        results=all_ok(Item.objects.get(pk=item.id).product_model),
        actor="test",
        **kwargs,
    )


# --- Signature ------------------------------------------------------------------------------


def test_signature_is_stored_with_the_inspection(item, inspector, all_ok):
    view = record(item, inspector, all_ok, signature=png_bytes())
    assert view.signature.startswith(f"inspections/{item.id}/signatures/")
    stored = Inspection.objects.get(pk=view.id)
    assert stored.signature.read().startswith(inspections.PNG_SIGNATURE)


def test_signature_is_optional(item, inspector, all_ok):
    assert record(item, inspector, all_ok).signature == ""


@pytest.mark.parametrize(
    "data",
    [b"", b"GIF89a....", inspections.PNG_SIGNATURE],
    ids=["empty", "not-png", "header-only"],
)
def test_signature_must_be_png(item, inspector, all_ok, data):
    with pytest.raises(InvalidDataError):
        record(item, inspector, all_ok, signature=data)
    assert not Inspection.objects.exists()


def test_signature_size_is_limited(item, inspector, all_ok):
    data = inspections.PNG_SIGNATURE + b"0" * inspections.MAX_SIGNATURE_BYTES
    with pytest.raises(InvalidDataError):
        record(item, inspector, all_ok, signature=data)


def test_signature_in_register_csv_pdf_and_export(
    item, inspector, all_ok, make_item, harness_model
):
    view = record(item, inspector, all_ok, signature=png_bytes())
    unsigned = make_item(harness_model, label="H-2")
    record(unsigned, inspector, all_ok)

    rows = list(
        csv.reader(io.StringIO(register.register_csv(register.safety_register())), delimiter=";")
    )
    signed_column = len(rows[0]) - 1
    by_label = {row[2]: row for row in rows[1:]}
    assert by_label["H-1"][signed_column]
    assert by_label["H-2"][signed_column] == ""
    assert all(len(row) == len(rows[0]) for row in rows)

    pdf = register_pdf(register.safety_register(item_refs=["H-1"]))
    assert b"/Subtype /Image" in pdf

    data = export.export_data()
    assert view.signature in data.files


def test_missing_signature_file_does_not_break_the_pdf(item, inspector, all_ok):
    view = record(item, inspector, all_ok, signature=png_bytes())
    Inspection.objects.get(pk=view.id).signature.storage.delete(view.signature)
    assert register_pdf(register.safety_register()).startswith(b"%PDF")


# --- Labels ---------------------------------------------------------------------------------


def test_field_item_url():
    assert labels.field_item_url("https://epi.example.org/", 7) == (
        "https://epi.example.org/field/items/7/"
    )
    assert labels.field_item_url("http://192.168.2.5:8000/anything", 7) == (
        "http://192.168.2.5:8000/field/items/7/"
    )


@pytest.mark.parametrize("url", ["", "epi.example.org", "ftp://epi.example.org"])
def test_field_item_url_needs_http(url):
    with pytest.raises(InvalidDataError):
        labels.field_item_url(url, 1)


def test_labels_fill_sheets_and_skip_used_ones(harness_model, make_item):
    for _ in range(labels.LABELS_PER_SHEET):
        make_item(harness_model)
    fleet = labels.label_items()
    content = labels.labels_pdf(fleet, "https://epi.example.org")
    assert content.startswith(b"%PDF")
    assert pdf_pages(content) == 1
    assert pdf_pages(labels.labels_pdf(fleet, "https://epi.example.org", skip=1)) == 2


@pytest.mark.parametrize("skip", [-1, labels.LABELS_PER_SHEET])
def test_labels_skip_range(item, skip):
    with pytest.raises(InvalidDataError):
        labels.labels_pdf(labels.label_items(), "https://epi.example.org", skip=skip)


def test_labels_need_items(db):
    with pytest.raises(InvalidDataError):
        labels.labels_pdf([], "https://epi.example.org")


def test_label_items_leave_out_retired(item, harness_model, make_item):
    retired = make_item(harness_model, label="H-9")
    items.change_status(retired.id, "retired", actor="t", reason="Usé")
    assert [i.pk for i in labels.label_items()] == [item.id]
    assert [i.pk for i in labels.label_items(["H-9"])] == [retired.id]


def run(capsys, *argv):
    code = main(list(argv))
    out, err = capsys.readouterr()
    return code, out, err


def test_cli_labels(capsys, item, tmp_path):
    target = tmp_path / "labels.pdf"
    code, _out, err = run(
        capsys, "labels", "--base-url", "https://epi.example.org", "-o", str(target)
    )
    assert code == EXIT_OK, err
    assert target.read_bytes().startswith(b"%PDF")


def test_cli_labels_base_url_from_settings(capsys, item, tmp_path, settings):
    settings.GWIRIEK_BASE_URL = "https://epi.example.org"
    target = tmp_path / "labels.pdf"
    code, _out, err = run(capsys, "etiquettes", "--item", "H-1", "-o", str(target))
    assert code == EXIT_OK, err


def test_cli_labels_needs_base_url(capsys, item, tmp_path, settings):
    settings.GWIRIEK_BASE_URL = ""
    code, _out, err = run(capsys, "labels", "-o", str(tmp_path / "x.pdf"))
    assert code == EXIT_USAGE
    assert "--base-url" in err


# --- Field pages ----------------------------------------------------------------------------


def test_field_pages_need_staff(client, item):
    for url in (
        reverse("field:home"),
        reverse("field:item", args=[item.id]),
        reverse("field:inspect", args=[item.id]),
    ):
        response = client.get(url)
        assert response.status_code == 302
        assert "/login/" in response["Location"]


def test_home_finds_by_label(admin_client, item):
    response = admin_client.get(reverse("field:home"), {"q": "H-1"})
    assert response["Location"] == reverse("field:item", args=[item.id])


def test_home_finds_by_label_url(admin_client, item):
    url = "http://testserver" + reverse("field:item", args=[item.id])
    response = admin_client.get(reverse("field:home"), {"q": url})
    assert response["Location"] == reverse("field:item", args=[item.id])


def test_home_refuses_another_instance_label(admin_client, item):
    url = "https://other.example.org" + reverse("field:item", args=[item.id])
    response = admin_client.get(reverse("field:home"), {"q": url})
    assert response.status_code == 200
    assert "other.example.org" in response.context["error"]


def test_home_reports_unknown(admin_client, db):
    response = admin_client.get(reverse("field:home"), {"q": "nope"})
    assert response.status_code == 200
    assert response.context["error"]


def test_item_card(admin_client, item, inspector, all_ok):
    record(item, inspector, all_ok, signature=png_bytes())
    response = admin_client.get(reverse("field:item", args=[item.id]))
    assert response.status_code == 200
    body = response.content.decode()
    assert "H-1" in body
    assert response.context["item"].end_of_life.disclaimer in body
    assert reverse("field:inspect", args=[item.id]) in body


def test_unknown_item_is_404(admin_client, db):
    assert admin_client.get(reverse("field:item", args=[999])).status_code == 404


def inspect_post(item, inspector, **overrides):
    data = {
        "inspector": inspector.id,
        "inspected_on": "",
        "decision": "valid",
        "comment": "",
        "signature": data_url(png_bytes()),
    }
    for number, _point in enumerate(Item.objects.get(pk=item.id).product_model.checklist, 1):
        data[f"point_{number}"] = "ok"
    data.update(overrides)
    return data


def test_inspect_form_shows_the_checklist(admin_client, item, inspector):
    response = admin_client.get(reverse("field:inspect", args=[item.id]))
    assert response.status_code == 200
    body = response.content.decode()
    for point in Item.objects.get(pk=item.id).product_model.checklist:
        assert point in body
    assert 'id="signature-pad"' in body
    assert "novalidate" in body  # hidden radios would make browser errors invisible


def test_inspect_records_a_signed_inspection(admin_client, item, inspector, today):
    url = reverse("field:inspect", args=[item.id])
    data = inspect_post(item, inspector, inspected_on=today.isoformat())
    response = admin_client.post(url, data)
    assert response.status_code == 302, response.context["form"].errors
    recorded = Inspection.objects.get()
    assert response["Location"] == (
        reverse("field:item", args=[item.id]) + f"?recorded={recorded.id}"
    )
    assert recorded.actor == "field:admin"
    assert recorded.signature.name
    assert [r["result"] for r in recorded.checklist_results] == ["ok", "ok"]
    # The inspector is remembered for the next item.
    form = admin_client.get(url).context["form"]
    assert form.initial["inspector"] == inspector.id


def test_inspect_requires_a_signature(admin_client, item, inspector, today):
    data = inspect_post(item, inspector, inspected_on=today.isoformat(), signature="")
    response = admin_client.post(reverse("field:inspect", args=[item.id]), data)
    assert response.status_code == 200
    assert "signature" in response.context["form"].errors
    assert not Inspection.objects.exists()


def test_inspect_rejects_a_bad_signature(admin_client, item, inspector, today):
    data = inspect_post(
        item, inspector, inspected_on=today.isoformat(), signature="data:image/png;base64,!!"
    )
    response = admin_client.post(reverse("field:inspect", args=[item.id]), data)
    assert "signature" in response.context["form"].errors


def test_inspect_shows_service_rules(admin_client, item, inspector, today):
    data = inspect_post(item, inspector, inspected_on=today.isoformat(), point_1="nok")
    response = admin_client.post(reverse("field:inspect", args=[item.id]), data)
    assert response.status_code == 200
    assert response.context["form"].non_field_errors()
    assert 'role="alert"' in response.content.decode()
    assert not Inspection.objects.exists()


def test_retired_item_cannot_be_inspected(admin_client, item):
    items.change_status(item.id, "retired", actor="t", reason="Usé")
    response = admin_client.get(reverse("field:inspect", args=[item.id]))
    assert response["Location"] == reverse("field:item", args=[item.id])
    card = admin_client.get(reverse("field:item", args=[item.id]))
    assert reverse("field:inspect", args=[item.id]) not in card.content.decode()


# --- Admin ----------------------------------------------------------------------------------


def test_admin_prints_labels(admin_client, item, settings):
    settings.GWIRIEK_BASE_URL = ""
    response = admin_client.post(
        reverse("admin:equipment_item_changelist"),
        {"action": "print_labels", "_selected_action": [item.id]},
    )
    assert response.status_code == 200
    assert response["Content-Type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")


def test_admin_shows_the_signature(admin_client, item, inspector, all_ok):
    view = record(item, inspector, all_ok, signature=png_bytes())
    response = admin_client.get(reverse("admin:equipment_inspection_change", args=[view.id]))
    assert response.status_code == 200
    assert "<img" in response.content.decode()


# --- Offline: idempotent recording ----------------------------------------------------------


def test_client_reference_records_once(item, inspector, all_ok):
    first = record(item, inspector, all_ok, client_reference="abc123")
    again = record(item, inspector, all_ok, client_reference="abc123")
    assert again.id == first.id
    assert Inspection.objects.count() == 1
    found = inspections.find_by_client_reference("abc123")
    assert found is not None
    assert found.id == first.id
    assert inspections.find_by_client_reference("") is None
    assert inspections.find_by_client_reference("unknown") is None


def test_client_reference_of_another_item(item, inspector, all_ok, harness_model, make_item):
    record(item, inspector, all_ok, client_reference="abc123")
    other = make_item(harness_model, label="H-2")
    with pytest.raises(OperationNotAllowedError):
        record(other, inspector, all_ok, client_reference="abc123")


def test_client_reference_length(item, inspector, all_ok):
    with pytest.raises(InvalidDataError):
        record(item, inspector, all_ok, client_reference="x" * 65)


def test_inspect_sent_twice_is_recorded_once(admin_client, item, inspector, today):
    url = reverse("field:inspect", args=[item.id])
    data = inspect_post(item, inspector, inspected_on=today.isoformat(), submission_id="s1")
    first = admin_client.post(url, data)
    second = admin_client.post(url, data)
    recorded = Inspection.objects.get()
    assert recorded.client_reference == "s1"
    assert first["Location"] == second["Location"]
    assert second["Location"].endswith(f"?recorded={recorded.id}")


def test_retirement_sent_again_is_reported_recorded(admin_client, item, inspector, today):
    url = reverse("field:inspect", args=[item.id])
    data = inspect_post(
        item,
        inspector,
        inspected_on=today.isoformat(),
        submission_id="s2",
        decision="retire",
        comment="Sangle coupée",
    )
    admin_client.post(url, data)
    again = admin_client.post(url, data)  # the item is retired now
    assert again["Location"].endswith(f"?recorded={Inspection.objects.get().id}")


def test_form_carries_a_submission_id(admin_client, item, inspector):
    response = admin_client.get(reverse("field:inspect", args=[item.id]))
    assert response.context["form"]["submission_id"].value()
    assert 'name="submission_id"' in response.content.decode()


# --- Offline: pages kept by the service worker ----------------------------------------------


def test_pages_are_marked_cacheable(admin_client, item, inspector, today):
    header = "X-Gwiriek-Cacheable"
    assert admin_client.get(reverse("field:home")).has_header(header)
    assert admin_client.get(reverse("field:item", args=[item.id])).has_header(header)
    assert admin_client.get(reverse("field:inspect", args=[item.id])).has_header(header)
    assert not admin_client.get(reverse("field:home"), {"q": "nope"}).has_header(header)
    refused = admin_client.post(
        reverse("field:inspect", args=[item.id]),
        inspect_post(item, inspector, inspected_on=today.isoformat(), signature=""),
    )
    assert not refused.has_header(header)


def test_page_with_a_message_is_not_cacheable(admin_client, item, inspector, today):
    response = admin_client.post(
        reverse("field:inspect", args=[item.id]),
        inspect_post(item, inspector, inspected_on=today.isoformat()),
        follow=True,
    )
    assert "Vérification enregistrée." in response.content.decode()
    assert not response.has_header("X-Gwiriek-Cacheable")


def test_manifest_is_public(client):
    response = client.get(reverse("field:manifest"))
    assert response.status_code == 200
    assert response["Content-Type"] == "application/manifest+json"
    data = response.json()
    assert data["start_url"] == data["scope"] == reverse("field:home")
    assert data["display"] == "standalone"
    assert {icon["sizes"] for icon in data["icons"]} == {"192x192", "512x512"}
    assert any(icon["purpose"] == "maskable" for icon in data["icons"])


def test_service_worker_is_public_and_versioned(client):
    from gwiriek.field.pwa import asset_version

    response = client.get(reverse("field:service_worker"))
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/javascript")
    assert response["Cache-Control"] == "no-cache"
    body = response.content.decode()
    assert asset_version() in body
    # escapejs writes "=" as \u003D, which JavaScript reads back as "=".
    assert f"/static/field/pwa.js?v\\u003D{asset_version()}" in body
    assert reverse("field:offline") in body


def test_shell_assets_exist():
    from gwiriek.field.pwa import SHELL_ASSETS, STATIC_DIR, asset_version

    assert all((STATIC_DIR / name).is_file() for name in SHELL_ASSETS)
    assert len(asset_version()) == 10


def test_offline_page_is_public(client):
    response = client.get(reverse("field:offline"))
    assert response.status_code == 200
    assert reverse("field:home") in response.content.decode()


def test_offline_index(admin_client, client, item, harness_model, make_item):
    retired = make_item(harness_model, label="H-9")
    items.change_status(retired.id, "retired", actor="t", reason="Usé")
    assert client.get(reverse("field:offline_index")).status_code == 302
    data = admin_client.get(reverse("field:offline_index")).json()
    item_url = reverse("field:item", args=[item.id])
    assert [i["url"] for i in data["items"]] == [item_url]
    assert data["items"][0]["label"] == "H-1"
    assert data["pages"] == [
        reverse("field:home"),
        item_url,
        reverse("field:inspect", args=[item.id]),
    ]
    assert data["prepared_at"]


def test_field_pages_link_the_app(admin_client, item):
    body = admin_client.get(reverse("field:item", args=[item.id])).content.decode()
    assert reverse("field:manifest") in body
    assert 'id="pwa-texts"' in body
    assert 'id="outbox"' in body


def test_home_offers_the_scanner(admin_client):
    body = admin_client.get(reverse("field:home")).content.decode()
    assert 'id="scan"' in body
    assert "/static/field/scan.js?v=" in body
    assert 'id="scanner-zoom"' in body
    assert 'id="scanner-torch"' in body
