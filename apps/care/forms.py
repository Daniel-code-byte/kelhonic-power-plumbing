from django import forms
from django.utils.translation import gettext as _, gettext_lazy

from apps.core.forms import BootstrapFormMixin, HoneypotMixin, translate_form
from apps.network.models import Professional, Town

from .models import MaintenancePlan, PlanSubscription, WarrantyClaim


class PlanRequestForm(BootstrapFormMixin, HoneypotMixin, forms.ModelForm):
    consent = forms.BooleanField(required=True, label=gettext_lazy("I agree that Kelhonic may contact me about this plan."))

    class Meta:
        model = PlanSubscription
        fields = ["customer_name", "phone", "email", "town", "location_detail", "property_note"]
        widgets = {"phone": forms.TextInput(attrs={"inputmode": "tel", "autocomplete": "tel"})}

    def __init__(self, *a, plan=None, **k):
        super().__init__(*a, **k)
        translate_form(self)
        towns = Town.objects.select_related("region").order_by("region__name", "name")
        if plan:
            towns = towns.filter(region__country=plan.country)
        self.fields["town"].queryset = towns
        self.fields["town"].label_from_instance = lambda t: f"{t.name} — {t.region.name}"

    def clean_phone(self):
        from apps.callcenter.services import valid_phone
        v = self.cleaned_data["phone"].strip()
        if not valid_phone(v):
            raise forms.ValidationError(_("Please enter a valid phone number, e.g. +254 712 345 678."))
        return v


class TrackForm(forms.Form):
    reference = forms.CharField(label=gettext_lazy("Reference number"), max_length=60,
                                widget=forms.TextInput(attrs={"class": "form-control form-control-lg", "autocapitalize": "characters",
                                                              "spellcheck": "false", "placeholder": "KPP-JOB-20261123-AB12C"}))
    phone = forms.CharField(label=gettext_lazy("Phone number you gave us"), max_length=30,
                            widget=forms.TextInput(attrs={"class": "form-control form-control-lg", "inputmode": "tel", "autocomplete": "tel"}))


class PlanForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = MaintenancePlan
        fields = ["name", "name_sw", "country", "trade", "summary", "summary_sw", "includes", "includes_sw", "visits_per_year",
                  "price_per_year", "is_active", "order"]
        widgets = {"includes": forms.Textarea(attrs={"rows": 5}), "includes_sw": forms.Textarea(attrs={"rows": 5})}
        labels = {"price_per_year": "Price per year, before tax"}
        help_texts = {"price_per_year": "The website shows customers the full price with the country's tax added, "
                                        "which is what their invoice charges."}


class ActivateForm(BootstrapFormMixin, forms.Form):
    start_date = forms.DateField(label="First visit on", widget=forms.DateInput(attrs={"type": "date"}))
    professional = forms.ModelChoiceField(label="Technician for the visits", queryset=Professional.objects.none(), required=False)
    bill = forms.BooleanField(label="Issue the yearly invoice now", required=False, initial=True)

    def __init__(self, *a, plan=None, **k):
        super().__init__(*a, **k)
        qs = Professional.objects.filter(is_approved=True).order_by("display_name")
        if plan and plan.trade == "electrical":
            qs = qs.filter(profession__in=["electrician", "both"])
        elif plan and plan.trade == "plumbing":
            qs = qs.filter(profession__in=["plumber", "both"])
        self.fields["professional"].queryset = qs


class ClaimDecisionForm(BootstrapFormMixin, forms.Form):
    professional = forms.ModelChoiceField(label="Technician for the repair visit", queryset=Professional.objects.filter(is_approved=True),
                                          required=False, help_text="Leave blank to send the original technician")
    scheduled_for = forms.DateTimeField(label="Visit time (optional)", required=False,
                                        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
                                        input_formats=["%Y-%m-%dT%H:%M"])
    note = forms.CharField(label="Note", required=False, widget=forms.Textarea(attrs={"rows": 2}))
