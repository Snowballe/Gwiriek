"""Field pages: mobile pages used on site, reached from an item's QR label."""

from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class FieldConfig(AppConfig):
    """Field pages application; it has no models and calls the equipment services."""

    name = "gwiriek.field"
    verbose_name = _("Field pages")
