"""Per-instance look: a stylesheet and two colours chosen by whoever runs the instance.

The stylesheet overrides the CSS variables of the admin (``--primary``, ``--header-bg``…) and
of the field pages (``--brand``, ``--bg``…). It is written inline in every page rather than
served as a file, so that the field pages kept offline carry it with them. It may show the
empty ``.gwiriek-logo`` element of both headers, for instance with a ``background-image``.
"""

import re
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpRequest

_HEX_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")


def load_stylesheet(path: str) -> str:
    """Read the instance stylesheet named by ``GWIRIEK_THEME_CSS``.

    Args:
        path: Path of the CSS file; empty for no theme.

    Returns:
        The stylesheet text, empty when no path is given.

    Raises:
        ImproperlyConfigured: The file cannot be read, or contains ``</``, which would close
            the ``<style>`` element it is written into.
    """
    if not path:
        return ""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise ImproperlyConfigured(f"GWIRIEK_THEME_CSS: cannot read {path}: {error}") from error
    if "</" in text:
        raise ImproperlyConfigured(
            f"GWIRIEK_THEME_CSS: {path} contains '</', which would end the <style> element."
        )
    return text


def parse_colour(name: str, value: str) -> str:
    """Check a colour setting given as ``#rrggbb``.

    Args:
        name: Name of the environment variable, for the error message.
        value: The value read.

    Returns:
        The colour, unchanged.

    Raises:
        ImproperlyConfigured: The value is not a six-digit hexadecimal colour.
    """
    if not _HEX_COLOUR.fullmatch(value):
        raise ImproperlyConfigured(f"{name}: expected a colour such as #1f4e5f, got {value!r}.")
    return value


def theme(request: HttpRequest) -> dict[str, Any]:
    """Template context processor: the instance stylesheet, colours and name.

    Args:
        request: The request (unused).

    Returns:
        Context entries prefixed with ``theme_``.
    """
    return {
        "theme_css": settings.GWIRIEK_THEME_CSS_TEXT,
        "theme_color": settings.GWIRIEK_THEME_COLOR,
        "theme_background": settings.GWIRIEK_THEME_BACKGROUND,
        "theme_name": settings.GWIRIEK_COMPANY_NAME or "Gwiriek",
    }
