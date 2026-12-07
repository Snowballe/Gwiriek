"""Form of the field inspection page; the rules are checked by the inspection service."""

import base64
import binascii
import uuid
from typing import Any

from django import forms
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from gwiriek.equipment import models
from gwiriek.equipment.services import inspections as inspection_services
from gwiriek.equipment.services import inspectors as inspector_services
from gwiriek.equipment.services._common import today
from gwiriek.equipment.services.errors import ServiceError

POINT_PREFIX = "point_"
#: An HTML date input only accepts ISO dates, whatever the language.
DATE_WIDGET = forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})
DATA_URL_PREFIX = "data:image/png;base64,"


def add_service_error(form: forms.BaseForm, exc: ServiceError) -> None:
    """Report a service error on a form, on the fields it names when possible."""
    fields = exc.details.get("fields")
    if not fields:
        form.add_error(None, exc.message)
        return
    for field, messages in fields.items():
        target = field if field in form.fields else None
        for message in messages:
            form.add_error(target, message)


class FieldInspectionForm(forms.Form):
    """Periodic inspection entered on a phone: checklist, decision and drawn signature."""

    inspector = forms.ModelChoiceField(
        label=_("Inspector"), queryset=models.Inspector.objects.none(), empty_label=None
    )
    inspected_on = forms.DateField(label=_("Inspection date"), widget=DATE_WIDGET)
    decision = forms.ChoiceField(
        label=_("Decision"), choices=models.InspectionDecision.choices, widget=forms.RadioSelect
    )
    comment = forms.CharField(
        label=_("Comment"), required=False, widget=forms.Textarea(attrs={"rows": 3})
    )
    next_due_on = forms.DateField(
        label=_("Next inspection (earlier than the model's interval)"),
        required=False,
        widget=DATE_WIDGET,
    )
    report = forms.FileField(label=_("Report"), required=False)
    report_received_on = forms.DateField(
        label=_("Report received on"),
        required=False,
        widget=DATE_WIDGET,
    )
    report_archive_location = forms.CharField(
        label=_("Report archive location"), required=False, max_length=200
    )
    submission_id = forms.CharField(
        widget=forms.HiddenInput,
        required=False,
        max_length=inspection_services.MAX_CLIENT_REFERENCE,
    )
    signature = forms.CharField(
        label=_("Inspector signature"),
        widget=forms.HiddenInput,
        error_messages={"required": _("The inspector must sign.")},
    )

    def __init__(self, *args: Any, item: models.Item, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.item = item
        self.fields["inspected_on"].initial = today()
        self.fields["submission_id"].initial = uuid.uuid4().hex
        inspector_field = self.fields["inspector"]
        assert isinstance(inspector_field, forms.ModelChoiceField)
        inspector_field.queryset = models.Inspector.objects.filter(active=True).select_related(
            "person"
        )
        for number, point in enumerate(item.product_model.checklist, 1):
            self.fields[f"{POINT_PREFIX}{number}"] = forms.ChoiceField(
                label=point, choices=models.CheckResult.choices, widget=forms.RadioSelect
            )

    def point_fields(self) -> list[forms.BoundField]:
        """Bound fields of the checklist points, in order."""
        return [self[name] for name in self.fields if name.startswith(POINT_PREFIX)]

    def results(self) -> list[tuple[str, str]]:
        """Checklist results by 1-based point number."""
        return [
            (name.removeprefix(POINT_PREFIX), self.cleaned_data[name])
            for name in self.fields
            if name.startswith(POINT_PREFIX) and name in self.cleaned_data
        ]

    def clean_signature(self) -> bytes:
        """Decode the PNG data URL drawn on the signature pad."""
        value = str(self.cleaned_data["signature"])
        if not value.startswith(DATA_URL_PREFIX):
            raise forms.ValidationError(gettext("Invalid signature image."))
        try:
            data = base64.b64decode(value.removeprefix(DATA_URL_PREFIX), validate=True)
        except (binascii.Error, ValueError) as exc:
            raise forms.ValidationError(gettext("Invalid signature image.")) from exc
        try:
            inspection_services.check_signature(data)
        except ServiceError as exc:
            raise forms.ValidationError(exc.message) from exc
        return data

    def clean(self) -> dict[str, Any]:
        """Run the service checks, so errors show before anything is written."""
        data = super().clean() or {}
        if self.errors:
            return data
        try:
            inspection_services.prepare_inspection(
                self.item,
                inspector_services.resolve_inspector(data["inspector"].pk),
                decision=data["decision"],
                results=self.results(),
                inspected_on=data["inspected_on"],
                next_due_on=data.get("next_due_on"),
                comment=data.get("comment", ""),
                has_report=bool(data.get("report")),
                report_received_on=data.get("report_received_on"),
                report_archive_location=data.get("report_archive_location", ""),
            )
        except ServiceError as exc:
            add_service_error(self, exc)
        return data
