"""URLs of the field pages, all reserved to logged-in staff (wrapped by ``admin_view``)."""

from django.contrib import admin
from django.urls import path

from gwiriek.field import views

app_name = "field"

urlpatterns = [
    path("", admin.site.admin_view(views.home), name="home"),
    path("items/<int:item_id>/", admin.site.admin_view(views.item), name="item"),
    path("items/<int:item_id>/inspect/", admin.site.admin_view(views.inspect), name="inspect"),
]
