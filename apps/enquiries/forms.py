from datetime import date

from django import forms

from django.utils.translation import gettext as _, gettext_lazy

from apps.core.forms import BootstrapFormMixin, HoneypotMixin, translate_form
from apps.services.models import ServiceCategory

from .models import Enquiry


class QuoteRequestForm(BootstrapFormMixin, HoneypotMixin, forms.ModelForm):
    consent = forms.BooleanField(
        required=True,
        label=gettext_lazy(
            "I consent to Kelhonic Power & Plumbing Solutions Limited processing the information above "
            "to respond to my enquiry, in line with the Privacy Policy."
        ),
        error_messages={"required": gettext_lazy("Please confirm consent so we can process your enquiry.")},
    )

    class Meta:
        model = Enquiry
        fields = [
            "full_name", "organisation", "email", "phone", "country", "county_state", "city",
            "project_location", "project_type", "service", "description", "estimated_budget",
            "budget_currency", "preferred_start_date", "preferred_contact_method", "attachment",
        ]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 5, "placeholder": "Describe the scope, site conditions and any timelines."}),
            "preferred_start_date": forms.DateInput(attrs={"type": "date"}),
            "estimated_budget": forms.NumberInput(attrs={"min": "0", "step": "0.01", "placeholder": "Optional"}),
            "phone": forms.TextInput(attrs={"placeholder": "+254… or +234…", "autocomplete": "tel", "inputmode": "tel"}),
            "email": forms.EmailInput(attrs={"autocomplete": "email"}),
            "full_name": forms.TextInput(attrs={"autocomplete": "name"}),
            "attachment": forms.ClearableFileInput(attrs={"accept": ".pdf,.jpg,.jpeg,.png,.webp", "data-max-mb": "10"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["service"].queryset = ServiceCategory.objects.active()
        self.fields["service"].empty_label = "Select a service"
        self.fields["country"].choices = [("", "Select country")] + list(self.fields["country"].choices)[1:]
        self.fields["project_type"].choices = [("", "Select project type")] + list(self.fields["project_type"].choices)[1:]
        self.fields["budget_currency"].choices = [("", "Currency")] + list(self.fields["budget_currency"].choices)[1:]
        self.fields["preferred_contact_method"].choices = list(Enquiry.ContactMethod.choices)
        self.fields["attachment"].help_text = "Optional. PDF, JPG, PNG or WEBP, max 10 MB."
        from apps.website.templatetags.site_tags import tr
        self.fields["service"].label_from_instance = lambda obj: tr(obj, "name")
        translate_form(self)

    def clean_phone(self):
        phone = self.cleaned_data["phone"].strip()
        digits = "".join(c for c in phone if c.isdigit())
        if not 9 <= len(digits) <= 15:
            raise forms.ValidationError(_("Enter a valid phone number."))
        return phone

    def clean_preferred_start_date(self):
        d = self.cleaned_data.get("preferred_start_date")
        if d and d < date.today():
            raise forms.ValidationError(_("The preferred start date cannot be in the past."))
        return d

    def clean_description(self):
        text = self.cleaned_data["description"].strip()
        if len(text) < 20:
            raise forms.ValidationError(_("Please give a little more detail (at least 20 characters)."))
        if text.lower().count("http") > 3:
            raise forms.ValidationError(_("Too many links in the description."))
        return text

    def clean(self):
        data = super().clean()
        if data.get("estimated_budget") and not data.get("budget_currency"):
            self.add_error("budget_currency", _("Select the currency for your budget."))
        return data
