"""Progressive web app support of the field pages: asset version and cacheable responses.

The service worker keeps a copy of the field pages for offline use. A page is stored only
when the response carries :data:`CACHEABLE_HEADER`, which the views leave out when the page
shows a one-time message (e.g. "Inspection recorded."), so that a message never comes back
from the cache.
"""

import hashlib
from functools import cache
from pathlib import Path
from typing import Any

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils.translation import gettext as _

STATIC_DIR = Path(__file__).resolve().parent / "static"
#: Files of the application shell, cached by the service worker under a versioned name.
SHELL_ASSETS = (
    "field/field.css",
    "field/pwa.js",
    "field/signature.js",
    "field/scan.js",
    "field/icons/icon-192.png",
    "field/icons/icon-512.png",
    "field/icons/icon-maskable-512.png",
)
#: Response header allowing the service worker to keep a copy of the page.
CACHEABLE_HEADER = "X-Gwiriek-Cacheable"


@cache
def asset_version() -> str:
    """Short hash of the shell assets: it changes whenever one of them changes.

    Returns:
        Ten hexadecimal characters, used in asset URLs and in the shell cache name.
    """
    digest = hashlib.sha256()
    for name in SHELL_ASSETS:
        digest.update(name.encode())
        digest.update((STATIC_DIR / name).read_bytes())
    return digest.hexdigest()[:10]


def pwa_texts() -> dict[str, str]:
    """Translated messages of ``pwa.js``, with Python-style placeholders.

    Returns:
        Messages by key.
    """
    return {
        "offline": _("Offline: pages and data as kept on this phone."),
        "pending": _("%(count)d inspection(s) waiting to be sent."),
        "pendingLogin": _("%(count)d inspection(s) waiting: log in again to send them."),
        "login": _("Log in"),
        "sendNow": _("Send now"),
        "sent": _("Inspection of %(item)s sent."),
        "refused": _("Inspection of %(item)s refused by the server: %(reasons)s"),
        "refusedUnknown": _("see the item's page."),
        "openItem": _("Open the item"),
        "discard": _("Discard"),
        "discardConfirm": _(
            "Discard this inspection? It was not recorded and will be lost; enter it again "
            "if needed."
        ),
        "recorded": _("Inspection recorded."),
        "queued": _(
            "No connection: the inspection is kept on this phone and will be sent when the "
            "connection comes back."
        ),
        "prepared": _("Ready offline: %(count)d items, prepared on %(date)s."),
        "notPrepared": _("Not prepared for offline use yet."),
        "preparing": _("Downloading %(done)d / %(total)d pages…"),
        "prepareFailed": _("%(count)d page(s) could not be downloaded; try again."),
        "prepareError": _("Preparation failed: check the connection and try again."),
    }


def render_page(
    request: HttpRequest, template: str, context: dict[str, Any], *, cacheable: bool = True
) -> HttpResponse:
    """Render a field page, marked cacheable unless it shows a one-time message.

    Args:
        request: The request.
        template: Template name.
        context: Template context; :func:`page_context` is added.
        cacheable: Whether the page may be kept offline at all.

    Returns:
        The response.
    """
    pending = len(messages.get_messages(request))
    response = render(request, template, {**context, **page_context()})
    if cacheable and not pending:
        response[CACHEABLE_HEADER] = "1"
    return response


def page_context() -> dict[str, Any]:
    """Context every field page needs: asset version and the messages of ``pwa.js``.

    Returns:
        Context entries.
    """
    return {"asset_version": asset_version(), "pwa_texts": pwa_texts()}
