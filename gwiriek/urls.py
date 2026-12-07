"""URL configuration: the Django admin, and the field pages under ``field/``.

The language switcher (``i18n/setlang/``), uploaded files, the full export and the field
pages are declared before the admin, which is mounted at the root and would otherwise catch
their URLs.

Uploaded files (attachments, inspection reports, written authorizations) are served to
logged-in staff only, in production as in development: they are never public.
"""

from django.conf import settings
from django.contrib import admin
from django.urls import include, path

from gwiriek.equipment.admin import export_view, media_view

urlpatterns = [
    path("i18n/", include("django.conf.urls.i18n")),
    path(
        f"{settings.MEDIA_URL.strip('/')}/<path:path>",
        admin.site.admin_view(media_view),
        name="gwiriek_media",
    ),
    path("export/", admin.site.admin_view(export_view), name="gwiriek_export"),
    path("field/", include("gwiriek.field.urls")),
    path("", admin.site.urls),
]
