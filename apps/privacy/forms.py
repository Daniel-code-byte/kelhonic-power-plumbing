from django import forms
from django.utils.translation import gettext_lazy as _

from apps.core.forms import BootstrapFormMixin, HoneypotMixin

from .models import DataRequest


class DataRequestForm(BootstrapFormMixin, HoneypotMixin, forms.Form):
    kind = forms.ChoiceField(label=_("What would you like us to do?"), choices=DataRequest.Kind.choices, widget=forms.RadioSelect)
    full_name = forms.CharField(label=_("Your full name"), max_length=150)
    email = forms.EmailField(label=_("Your email address"),
                             help_text=_("We'll send a link to this address to confirm it's you."))
    phone = forms.CharField(label=_("Phone number we may have (optional)"), max_length=30, required=False,
                            help_text=_("Helps us find records where we only have your phone number."))
    details = forms.CharField(label=_("Details (optional)"), required=False, widget=forms.Textarea(attrs={"rows": 4}),
                              help_text=_("For corrections, tell us what's wrong. For other requests, anything that helps us find your records."))


class CloseRequestForm(BootstrapFormMixin, forms.Form):
    status = forms.ChoiceField(choices=[(DataRequest.Status.DONE, "Completed"), (DataRequest.Status.DECLINED, "Declined, with reasons")])
    outcome = forms.CharField(label="Message to the person", widget=forms.Textarea(attrs={"rows": 5}),
                              help_text="Say what you did, or why the request was declined and how they can complain to the "
                                        "Office of the Data Protection Commissioner. This is emailed to them.")
