"""URLs of the field pages: pages reserved to logged-in staff, public PWA files."""

from django.contrib import admin
from django.urls import path

from gwiriek.field import views

app_name = "field"

urlpatterns = [
    path("", admin.site.admin_view(views.home), name="home"),
    path("items/<int:item_id>/", admin.site.admin_view(views.item), name="item"),
    path("items/<int:item_id>/inspect/", admin.site.admin_view(views.inspect), name="inspect"),
    path("offline/index.json", admin.site.admin_view(views.offline_index), name="offline_index"),
    # Public: hold no data, and browsers fetch them without following a login redirect.
    path("manifest.webmanifest", views.manifest, name="manifest"),
    path("sw.js", views.service_worker, name="service_worker"),
    path("offline/", views.offline, name="offline"),
]
