from django import forms
from django.forms import inlineformset_factory

from apps.core.forms import BootstrapFormMixin
from apps.network.models import Professional, Town

from .models import ContractSite, ServiceContract


class ContractForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ServiceContract
        fields = ["client", "name", "trade", "scope", "start_date", "end_date", "billing", "amount_per_period", "payment_days",
                  "visits_per_year", "response_hours", "default_professional", "account_manager", "notes"]
        widgets = {"start_date": forms.DateInput(attrs={"type": "date"}), "end_date": forms.DateInput(attrs={"type": "date"}),
                   "scope": forms.Textarea(attrs={"rows": 5}), "notes": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        from apps.accounts.models import CustomUser
        from apps.clients.models import Client
        self.fields["client"].queryset = Client.objects.filter(is_archived=False).order_by("organisation", "name") \
            if hasattr(Client, "is_archived") else Client.objects.order_by("name")
        self.fields["default_professional"].queryset = Professional.objects.filter(is_approved=True)
        self.fields["account_manager"].queryset = CustomUser.objects.filter(is_active=True, user_type="staff")

    def clean(self):
        d = super().clean()
        if d.get("start_date") and d.get("end_date") and d["end_date"] <= d["start_date"]:
            self.add_error("end_date", "Must be after the start date.")
        return d


class SiteForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ContractSite
        fields = ["name", "town", "address", "contact_name", "contact_phone", "professional", "next_visit_on", "is_active"]
        widgets = {"next_visit_on": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["town"].queryset = Town.objects.select_related("region").order_by("name")
        self.fields["professional"].queryset = Professional.objects.filter(is_approved=True)
        self.fields["professional"].required = False


SiteFormSet = inlineformset_factory(ServiceContract, ContractSite, form=SiteForm, extra=2, can_delete=True)


class CalloutForm(BootstrapFormMixin, forms.Form):
    site = forms.ModelChoiceField(ContractSite.objects.none())
    problem = forms.CharField(label="Fault reported", widget=forms.Textarea(attrs={"rows": 2}), max_length=1000)

    def __init__(self, *a, contract=None, **kw):
        super().__init__(*a, **kw)
        if contract is not None:
            self.fields["site"].queryset = contract.sites.filter(is_active=True)
