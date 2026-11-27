"""URL configuration: the Django admin is the only web interface of the core.

The language switcher (``i18n/setlang/``) and the full export are declared before the
admin, which is mounted at the root and would otherwise catch their URLs.
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from gwiriek.equipment.admin import export_view

urlpatterns = [
    path("i18n/", include("django.conf.urls.i18n")),
    path("export/", admin.site.admin_view(export_view), name="gwiriek_export"),
    path("", admin.site.urls),
    *static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT),
]
