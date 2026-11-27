from django import forms
from django.contrib.auth import get_user_model, password_validation
from django.contrib.auth.forms import AuthenticationForm

from apps.clients.models import Client
from apps.core.forms import BootstrapFormMixin, HoneypotMixin
from apps.core.models import CountryConfiguration

from .models import SupportTicket, TicketMessage

User = get_user_model()


class PortalLoginForm(BootstrapFormMixin, AuthenticationForm):
    username = forms.CharField(label="Email address", widget=forms.EmailInput(attrs={"autofocus": True, "autocomplete": "email"}))
    password = forms.CharField(label="Password", strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))
    error_messages = {"invalid_login": "The email or password is incorrect.", "inactive": "This account is not active yet."}


class RegisterForm(BootstrapFormMixin, HoneypotMixin, forms.Form):
    full_name = forms.CharField(max_length=150)
    email = forms.EmailField()
    phone = forms.CharField(max_length=30)
    organisation = forms.CharField(max_length=200, required=False, label="Company or organisation (optional)")
    country = forms.ModelChoiceField(queryset=CountryConfiguration.objects.none(), empty_label="Select country")
    password1 = forms.CharField(label="Password", strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
                                help_text="At least 10 characters.")
    password2 = forms.CharField(label="Confirm password", strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    consent = forms.BooleanField(label="I agree to the Terms and Conditions and the Privacy Policy.")
    age_confirmed = forms.BooleanField(label="I am 18 or older.",
                                       error_messages={"required": "Client accounts are for adults. A parent or guardian can "
                                                                   "create the account instead."})

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["country"].queryset = CountryConfiguration.objects.active()

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email, is_active=True).exists():
            raise forms.ValidationError("An account with this email already exists. Sign in or reset your password.")
        return email

    def clean(self):
        data = super().clean()
        p1, p2 = data.get("password1"), data.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "The two passwords do not match.")
        if p1:
            try:
                password_validation.validate_password(p1, User(email=data.get("email", ""), first_name=data.get("full_name", "")))
            except forms.ValidationError as e:
                self.add_error("password1", e)
        return data


class ProfileForm(BootstrapFormMixin, forms.ModelForm):
    """Clients may update contact details only — not name, email or internal fields."""

    class Meta:
        model = Client
        fields = ["phone", "physical_address", "city", "county_state"]
        widgets = {"physical_address": forms.Textarea(attrs={"rows": 2})}


class TicketForm(BootstrapFormMixin, forms.ModelForm):
    message = forms.CharField(widget=forms.Textarea(attrs={"rows": 5}))

    class Meta:
        model = SupportTicket
        fields = ["category", "project", "subject"]

    def __init__(self, *a, client=None, **kw):
        super().__init__(*a, **kw)
        self.fields["project"].queryset = client.projects.filter(is_archived=False) if client else self.fields["project"].queryset.none()
        self.fields["project"].required = False
        self.fields["project"].empty_label = "Not about a specific project"


class TicketMessageForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = TicketMessage
        fields = ["body"]
        widgets = {"body": forms.Textarea(attrs={"rows": 3})}
        labels = {"body": "Your reply"}


class PayLookupForm(BootstrapFormMixin, HoneypotMixin, forms.Form):
    invoice_number = forms.CharField(label="Invoice number", max_length=40,
                                     widget=forms.TextInput(attrs={"placeholder": "e.g. KPP-INV-20261121-ABCDE", "autocapitalize": "characters"}))
    email = forms.EmailField(label="Email address the invoice was sent to", widget=forms.EmailInput(attrs={"autocomplete": "email"}))

    def clean_invoice_number(self):
        return self.cleaned_data["invoice_number"].strip().upper()


class ReceiptDetailsForm(BootstrapFormMixin, forms.Form):
    """Collected before every online payment: a detailed receipt is always produced."""

    receipt_name = forms.CharField(label="Name on receipt", max_length=150)
    receipt_email = forms.EmailField(label="Email the receipt to")
    receipt_phone = forms.CharField(label="Phone number", max_length=30)
    receipt_organisation = forms.CharField(label="Company / organisation (optional)", max_length=200, required=False)
    receipt_tax_pin = forms.CharField(label="KRA PIN / TIN (optional)", max_length=40, required=False,
                                      help_text="Printed on the receipt for your tax records.")
    confirm_receipt = forms.BooleanField(
        label="Produce a detailed receipt for this payment and email it to me.",
        error_messages={"required": "Please confirm the receipt details before paying."},
    )

    @classmethod
    def initial_for(cls, client):
        return {"receipt_name": client.name, "receipt_email": client.email, "receipt_phone": client.phone,
                "receipt_organisation": client.organisation, "receipt_tax_pin": (client.kra_pin or client.registration_details)[:40],
                "confirm_receipt": True}

    def clean_receipt_phone(self):
        phone = self.cleaned_data["receipt_phone"].strip()
        if not 9 <= len("".join(c for c in phone if c.isdigit())) <= 15:
            raise forms.ValidationError("Enter a valid phone number.")
        return phone

    def receipt(self):
        d = self.cleaned_data
        return {"name": d["receipt_name"], "phone": d["receipt_phone"], "organisation": d["receipt_organisation"],
                "tax_pin": d["receipt_tax_pin"]}
