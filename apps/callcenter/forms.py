from django import forms
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.utils.translation import gettext as _, gettext_lazy

from apps.core.forms import BootstrapFormMixin, HoneypotMixin, translate_form

from .models import CallAttempt, CallbackRequest
from .services import valid_phone


class CallbackForm(BootstrapFormMixin, HoneypotMixin, forms.ModelForm):
    """Public 'Request a call back' form."""
    consent = forms.BooleanField(required=True, label=gettext_lazy("I agree that Kelhonic may call me about this request."))

    class Meta:
        model = CallbackRequest
        fields = ["full_name", "phone", "country", "location", "topic", "preferred_time", "message", "email"]
        widgets = {"message": forms.Textarea(attrs={"rows": 3, "maxlength": 1000}),
                   "phone": forms.TextInput(attrs={"inputmode": "tel", "autocomplete": "tel"}),
                   "full_name": forms.TextInput(attrs={"autocomplete": "name"}),
                   "email": forms.EmailInput(attrs={"autocomplete": "email"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        translate_form(self)
        self.fields["topic"].initial = ""
        self.fields["topic"].choices = [("", _("Choose one"))] + list(CallbackRequest.Topic.choices)

    def clean_phone(self):
        phone = self.cleaned_data["phone"].strip()
        if not valid_phone(phone):
            raise forms.ValidationError(_("Please enter a valid phone number, e.g. +254 712 345 678."))
        return phone

    def clean_full_name(self):
        name = self.cleaned_data["full_name"].strip()
        if len(name) < 2:
            raise forms.ValidationError(_("Please enter your name."))
        return name


class LogCallForm(BootstrapFormMixin, forms.Form):
    result = forms.ChoiceField(label="What happened?", choices=CallAttempt.Result.choices, widget=forms.RadioSelect)
    minutes = forms.IntegerField(label="Call length (minutes, optional)", required=False, min_value=0, max_value=600)
    notes = forms.CharField(label="Notes", required=False, widget=forms.Textarea(attrs={"rows": 3}))
    call_again_at = forms.DateTimeField(label="Call again at (optional)", required=False,
                                        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
                                        input_formats=["%Y-%m-%dT%H:%M"])

    def clean_call_again_at(self):
        v = self.cleaned_data.get("call_again_at")
        if v and v < timezone.now():
            raise forms.ValidationError("Choose a time in the future.")
        return v


class CompleteForm(BootstrapFormMixin, forms.Form):
    outcome = forms.ChoiceField(label="Outcome", choices=[("", "Choose the outcome")] + list(CallbackRequest.Outcome.choices))
    note = forms.CharField(label="Summary (optional)", required=False, widget=forms.Textarea(attrs={"rows": 2}))


class InboundCallForm(BootstrapFormMixin, forms.ModelForm):
    """A call a staff member received directly: record it so every call is on file."""
    result_note = forms.CharField(label="What was discussed", widget=forms.Textarea(attrs={"rows": 3}))
    minutes = forms.IntegerField(label="Call length (minutes, optional)", required=False, min_value=0, max_value=600)
    follow_up = forms.BooleanField(label="We need to call this customer back", required=False)
    outcome = forms.ChoiceField(label="Outcome (if finished)", required=False,
                                choices=[("", "—")] + list(CallbackRequest.Outcome.choices))

    class Meta:
        model = CallbackRequest
        fields = ["full_name", "phone", "email", "country", "location", "topic", "priority"]

    def clean_phone(self):
        phone = self.cleaned_data["phone"].strip()
        if not valid_phone(phone):
            raise forms.ValidationError("Enter a valid phone number.")
        return phone

    def clean(self):
        data = super().clean()
        if not data.get("follow_up") and not data.get("outcome"):
            self.add_error("outcome", "Choose the outcome, or tick that the customer needs a call back.")
        return data


def desk_agents():
    from apps.accounts.permissions import Perm, has_perm
    User = get_user_model()
    return [u for u in User.objects.filter(is_active=True, user_type=User.UserType.STAFF).select_related("role").order_by("first_name", "username")
            if has_perm(u, Perm.CALL_CENTER)]
