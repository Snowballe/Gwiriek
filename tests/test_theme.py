"""Per-instance look: stylesheet, colours and company name in the admin and field pages."""

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.urls import reverse

from gwiriek.theme import load_stylesheet, parse_colour

THEME = ":root { --brand: #7a4224; --primary: #7a4224; }"


def test_no_stylesheet_without_path():
    assert load_stylesheet("") == ""


def test_stylesheet_is_read(tmp_path):
    path = tmp_path / "theme.css"
    path.write_text(THEME, encoding="utf-8")
    assert load_stylesheet(str(path)) == THEME


def test_missing_stylesheet_is_refused(tmp_path):
    with pytest.raises(ImproperlyConfigured, match="cannot read"):
        load_stylesheet(str(tmp_path / "absent.css"))


def test_stylesheet_cannot_close_its_element(tmp_path):
    path = tmp_path / "theme.css"
    path.write_text("a {} </style><script>alert(1)</script>", encoding="utf-8")
    with pytest.raises(ImproperlyConfigured, match="</"):
        load_stylesheet(str(path))


@pytest.mark.parametrize("value", ["#7a4224", "#ABCDEF"])
def test_colour_accepted(value):
    assert parse_colour("GWIRIEK_THEME_COLOR", value) == value


@pytest.mark.parametrize("value", ["", "red", "#abc", "#7a4224;", "url(x)"])
def test_colour_refused(value):
    with pytest.raises(ImproperlyConfigured, match="GWIRIEK_THEME_COLOR"):
        parse_colour("GWIRIEK_THEME_COLOR", value)


def test_default_look(client, admin_client, settings):
    settings.GWIRIEK_COMPANY_NAME = ""
    settings.LANGUAGE_CODE = "en"
    login = client.get(reverse("admin:login")).content.decode()
    field = admin_client.get(reverse("field:home")).content.decode()
    assert "--brand: #7a4224" not in login + field
    assert "Gwiriek: PPE management" in login
    assert '<meta name="theme-color" content="#1f4e5f">' in field


def test_stylesheet_in_admin_and_field_pages(client, admin_client, settings):
    settings.GWIRIEK_THEME_CSS_TEXT = THEME
    assert THEME in client.get(reverse("admin:login")).content.decode()
    assert THEME in admin_client.get(reverse("admin:index")).content.decode()
    assert THEME in admin_client.get(reverse("field:home")).content.decode()


def test_company_name_in_headers(client, admin_client, settings):
    settings.GWIRIEK_COMPANY_NAME = "Rénaudy"
    settings.LANGUAGE_CODE = "en"
    login = client.get(reverse("admin:login")).content.decode()
    assert "Rénaudy: PPE management" in login
    assert "| Rénaudy</title>" in login
    assert "Rénaudy</a>" in admin_client.get(reverse("field:home")).content.decode()
    assert client.get(reverse("field:manifest")).json()["short_name"] == "Rénaudy"


def test_app_colours(client, admin_client, settings):
    settings.GWIRIEK_THEME_COLOR = "#7a4224"
    settings.GWIRIEK_THEME_BACKGROUND = "#f5ede3"
    manifest = client.get(reverse("field:manifest")).json()
    assert manifest["theme_color"] == "#7a4224"
    assert manifest["background_color"] == "#f5ede3"
    field = admin_client.get(reverse("field:home")).content.decode()
    assert '<meta name="theme-color" content="#7a4224">' in field
