"""Forms for the Phase 4 business modules."""
from decimal import Decimal

from django import forms
from django.contrib.auth import get_user_model
from django.forms import inlineformset_factory

from apps.clients.models import Client
from apps.clients.services import find_duplicate
from apps.core.forms import BootstrapFormMixin
from apps.core.models import CountryConfiguration
from apps.employees.models import Department, Employee, EmployeeDocument
from apps.enquiries.models import Enquiry, EnquiryNote
from apps.finance.models import Expense, PaymentMethod
from apps.invoices.models import Invoice, InvoiceItem
from apps.portal.models import TicketMessage
from apps.projects.models import Project, ProjectDocument, ProjectImage, ProjectMilestone, ProjectUpdate
from apps.quotations.models import Quotation, QuotationItem
from apps.services.models import ServiceCategory

User = get_user_model()
DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


def staff_users():
    return User.objects.filter(is_active=True, user_type=User.UserType.STAFF).order_by("first_name", "last_name")


class StaffChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.get_full_name() or obj.username}{f' — {obj.role.name}' if obj.role_id else ''}"


# ---------------------------------------------------------------- enquiries
class EnquiryWorkflowForm(BootstrapFormMixin, forms.ModelForm):
    assigned_to = StaffChoiceField(queryset=User.objects.none(), required=False, empty_label="Unassigned")

    class Meta:
        model = Enquiry
        fields = ["status", "assigned_to", "follow_up_date"]
        widgets = {"follow_up_date": DATE}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["assigned_to"].queryset = staff_users()


class EnquiryNoteForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = EnquiryNote
        fields = ["body"]
        widgets = {"body": forms.Textarea(attrs={"rows": 3, "placeholder": "Internal note — never shown to the client"})}
        labels = {"body": "Add internal note"}


class ManualEnquiryForm(BootstrapFormMixin, forms.ModelForm):
    """For enquiries received by phone, WhatsApp or walk-in."""

    class Meta:
        model = Enquiry
        fields = ["full_name", "organisation", "email", "phone", "country", "county_state", "city", "project_location",
                  "project_type", "service", "description", "estimated_budget", "budget_currency", "preferred_start_date",
                  "preferred_contact_method", "assigned_to", "follow_up_date"]
        widgets = {"description": forms.Textarea(attrs={"rows": 4}), "preferred_start_date": DATE, "follow_up_date": DATE}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["service"].queryset = ServiceCategory.objects.active()
        self.fields["assigned_to"].queryset = staff_users()


# ---------------------------------------------------------------- clients
class ClientForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Client
        fields = ["name", "organisation", "email", "phone", "country", "county_state", "city", "physical_address",
                  "category", "kra_pin", "registration_details", "notes"]
        widgets = {"physical_address": forms.Textarea(attrs={"rows": 2}), "notes": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["country"].queryset = CountryConfiguration.objects.active()

    def clean_kra_pin(self):
        from apps.etims.services import valid_pin
        pin = (self.cleaned_data.get("kra_pin") or "").strip().upper()
        if pin and not valid_pin(pin):
            raise forms.ValidationError("A KRA PIN is a letter, nine digits and a letter, e.g. A012345678B.")
        return pin

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        dup = find_duplicate(email, exclude_pk=self.instance.pk)
        if dup:
            raise forms.ValidationError(f"Client {dup.client_number} ({dup.name}) already uses this email address.")
        return email


# ---------------------------------------------------------------- quotations
class QuotationForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Quotation
        fields = ["client", "enquiry", "service_category", "project_title", "project_location", "country", "currency",
                  "issue_date", "expiry_date", "service_description", "tax_rate", "discount", "payment_terms",
                  "terms_and_conditions"]
        widgets = {"issue_date": DATE, "expiry_date": DATE, "service_description": forms.Textarea(attrs={"rows": 3}),
                   "payment_terms": forms.Textarea(attrs={"rows": 2}), "terms_and_conditions": forms.Textarea(attrs={"rows": 3})}
        help_texts = {"tax_rate": "Pre-filled from the country's tax configuration.",
                      "discount": "Fixed amount deducted before tax."}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["client"].queryset = Client.objects.filter(is_archived=False)
        self.fields["enquiry"].queryset = Enquiry.objects.filter(is_archived=False)
        self.fields["enquiry"].required = False
        self.fields["service_category"].queryset = ServiceCategory.objects.active()
        self.fields["country"].queryset = CountryConfiguration.objects.active()

    def clean(self):
        data = super().clean()
        country, currency = data.get("country"), data.get("currency")
        if country and currency and country.currency_id != currency.pk:
            self.add_error("currency", f"{country.name} quotations must be in {country.currency.code}.")
        if data.get("issue_date") and data.get("expiry_date") and data["expiry_date"] < data["issue_date"]:
            self.add_error("expiry_date", "Expiry date cannot be before the issue date.")
        return data


class LineItemForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        fields = ["description", "quantity", "unit", "unit_price"]
        widgets = {"quantity": forms.NumberInput(attrs={"step": "0.01", "min": "0.01"}),
                   "unit_price": forms.NumberInput(attrs={"step": "0.01", "min": "0"})}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        for f in self.fields.values():
            f.widget.attrs.pop("required", None)  # blank extra rows are allowed


class QuotationItemForm(LineItemForm):
    class Meta(LineItemForm.Meta):
        model = QuotationItem


class InvoiceItemForm(LineItemForm):
    class Meta(LineItemForm.Meta):
        model = InvoiceItem


QuotationItemFormSet = inlineformset_factory(Quotation, QuotationItem, form=QuotationItemForm, extra=3, can_delete=True,
                                             min_num=1, validate_min=True)
InvoiceItemFormSet = inlineformset_factory(Invoice, InvoiceItem, form=InvoiceItemForm, extra=3, can_delete=True,
                                           min_num=1, validate_min=True)


class ReasonForm(forms.Form):
    reason = forms.CharField(required=False, max_length=300, widget=forms.TextInput(attrs={"class": "form-control"}))


# ---------------------------------------------------------------- projects
class ProjectForm(BootstrapFormMixin, forms.ModelForm):
    project_manager = StaffChoiceField(queryset=User.objects.none(), required=False, empty_label="Not assigned")

    class Meta:
        model = Project
        fields = ["title", "client", "category", "country", "location", "latitude", "longitude", "description", "project_manager", "start_date",
                  "expected_completion_date", "completion_date", "budget", "contract_value", "status", "progress",
                  "internal_notes", "summary", "client_name", "show_client_name", "cover_image", "is_public", "is_featured"]
        widgets = {"start_date": DATE, "expected_completion_date": DATE, "completion_date": DATE,
                   "description": forms.Textarea(attrs={"rows": 4}), "internal_notes": forms.Textarea(attrs={"rows": 3}),
                   "progress": forms.NumberInput(attrs={"min": 0, "max": 100})}
        labels = {"is_public": "Approved for public website", "is_featured": "Feature on homepage"}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["project_manager"].queryset = staff_users()
        self.fields["client"].queryset = Client.objects.filter(is_archived=False)
        self.fields["category"].queryset = ServiceCategory.objects.active()
        self.fields["country"].queryset = CountryConfiguration.objects.active()

    def clean(self):
        data = super().clean()
        s, e = data.get("start_date"), data.get("expected_completion_date")
        if s and e and e < s:
            self.add_error("expected_completion_date", "Expected completion cannot be before the start date.")
        if data.get("is_public") and not data.get("summary"):
            self.add_error("summary", "Add a short public summary before publishing to the website.")
        return data


class AssignmentForm(forms.Form):
    employee = forms.ModelChoiceField(queryset=Employee.objects.none(), widget=forms.Select(attrs={"class": "form-select"}))
    role_on_project = forms.CharField(max_length=100, required=False, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Role on project"}))

    def __init__(self, *a, project=None, **kw):
        super().__init__(*a, **kw)
        qs = Employee.objects.filter(is_archived=False).exclude(employment_status=Employee.Status.EXITED)
        if project:
            qs = qs.exclude(assignments__project=project)
        self.fields["employee"].queryset = qs.select_related("department")


class MilestoneForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ProjectMilestone
        fields = ["title", "due_date", "client_visible"]
        widgets = {"due_date": DATE}


class ProjectUpdateForm(BootstrapFormMixin, forms.ModelForm):
    photos = forms.FileField(required=False, label="Photographs",
                             widget=forms.ClearableFileInput(attrs={"accept": ".jpg,.jpeg,.png,.webp", "class": "form-control"}))
    photo_kind = forms.ChoiceField(choices=ProjectImage.Kind.choices[:2], required=False,
                                   widget=forms.Select(attrs={"class": "form-select"}), label="Photo type")

    class Meta:
        model = ProjectUpdate
        fields = ["kind", "body", "progress", "client_visible"]
        widgets = {"body": forms.Textarea(attrs={"rows": 3}), "progress": forms.NumberInput(attrs={"min": 0, "max": 100})}
        labels = {"body": "Details", "progress": "Progress now (%)", "client_visible": "Share with client"}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["kind"].choices = [c for c in ProjectUpdate.Kind.choices if c[0] != ProjectUpdate.Kind.STATUS]

    def clean_photos(self):
        from apps.core.validators import validate_image_upload

        f = self.cleaned_data.get("photos")
        if f:
            validate_image_upload(f)
        return f


class ProjectDocumentForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ProjectDocument
        fields = ["title", "kind", "file", "client_visible"]


class ProjectStatusForm(forms.Form):
    status = forms.ChoiceField(choices=Project.Status.choices, widget=forms.Select(attrs={"class": "form-select"}))
    note = forms.CharField(required=False, max_length=300, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Optional note"}))


# ---------------------------------------------------------------- employees
class EmployeeForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Employee
        fields = ["full_name", "email", "phone", "department", "position", "country", "work_location", "employment_date",
                  "employment_type", "employment_status", "user", "qualifications", "licences", "licence_expiry",
                  "emergency_contact_name", "emergency_contact_phone", "emergency_contact_relationship", "photo", "notes"]
        widgets = {"employment_date": DATE, "licence_expiry": DATE, "qualifications": forms.Textarea(attrs={"rows": 3}),
                   "licences": forms.Textarea(attrs={"rows": 2}), "notes": forms.Textarea(attrs={"rows": 2})}
        labels = {"user": "Dashboard login (optional)"}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["country"].queryset = CountryConfiguration.objects.active()
        self.fields["department"].queryset = Department.objects.all()
        taken = Employee.objects.exclude(pk=self.instance.pk).exclude(user=None).values_list("user_id", flat=True)
        self.fields["user"].queryset = staff_users().exclude(pk__in=taken)
        self.fields["user"].required = False


class EmployeeDocumentForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = EmployeeDocument
        fields = ["title", "file"]


# ---------------------------------------------------------------- invoices, payments, expenses
class InvoiceForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Invoice
        fields = ["client", "project", "country", "currency", "issue_date", "due_date", "tax_rate", "discount", "notes",
                  "terms_and_conditions"]
        widgets = {"issue_date": DATE, "due_date": DATE, "notes": forms.Textarea(attrs={"rows": 2}),
                   "terms_and_conditions": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["client"].queryset = Client.objects.filter(is_archived=False)
        self.fields["project"].queryset = Project.objects.filter(is_archived=False)
        self.fields["project"].required = False
        self.fields["country"].queryset = CountryConfiguration.objects.active()

    def clean(self):
        data = super().clean()
        country, currency = data.get("country"), data.get("currency")
        if country and currency and country.currency_id != currency.pk:
            self.add_error("currency", f"{country.name} invoices must be in {country.currency.code}.")
        if data.get("issue_date") and data.get("due_date") and data["due_date"] < data["issue_date"]:
            self.add_error("due_date", "Due date cannot be before the issue date.")
        return data


class PaymentForm(BootstrapFormMixin, forms.Form):
    amount = forms.DecimalField(max_digits=16, decimal_places=2, min_value=Decimal("0.01"))
    payment_date = forms.DateField(widget=DATE)
    method = forms.ChoiceField(choices=[c for c in PaymentMethod.choices if c[0] != PaymentMethod.PAYSTACK])
    transaction_reference = forms.CharField(max_length=100, required=False, help_text="M-Pesa code or bank reference")
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))


class ExpenseForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Expense
        fields = ["category", "project", "description", "supplier", "amount", "country", "currency", "expense_date",
                  "payment_method", "receipt"]
        widgets = {"expense_date": DATE}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["project"].queryset = Project.objects.filter(is_archived=False)
        self.fields["project"].required = False
        self.fields["country"].queryset = CountryConfiguration.objects.active()
        self.fields["receipt"].help_text = "PDF or image, max 10 MB."

    def clean(self):
        data = super().clean()
        country, currency = data.get("country"), data.get("currency")
        if country and currency and country.currency_id != currency.pk:
            self.add_error("currency", f"{country.name} expenses must be in {country.currency.code}.")
        return data


class TicketReplyForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = TicketMessage
        fields = ["body"]
        widgets = {"body": forms.Textarea(attrs={"rows": 3})}
        labels = {"body": "Reply"}
