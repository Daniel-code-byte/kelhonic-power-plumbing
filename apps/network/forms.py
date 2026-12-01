from datetime import timedelta
from decimal import Decimal

from django import forms

from apps.core.validators import validate_image_upload
from django.forms import formset_factory
from django.utils.translation import gettext_lazy as _l

from apps.core.forms import BootstrapFormMixin, HoneypotMixin, translate_form

from django.utils import timezone

from .models import FieldJob, JobUpdate, PaymentReport, Professional, Qualification, Review, ServiceArea, Skill, Town


class PaymentReportForm(HoneypotMixin, BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = PaymentReport
        fields = ["reporter_name", "reporter_phone", "technician_name", "amount_requested", "details"]
        labels = {"reporter_name": "Your name", "reporter_phone": "Your phone number",
                  "technician_name": "Technician's name (if known)", "amount_requested": "Amount asked for (if any)",
                  "details": "What happened?"}
        widgets = {"details": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        translate_form(self)


class ReviewForm(BootstrapFormMixin, forms.ModelForm):
    rating = forms.TypedChoiceField(choices=[(i, str(i)) for i in range(5, 0, -1)], coerce=int, widget=forms.RadioSelect,
                                    label="Your rating")

    class Meta:
        model = Review
        fields = ["rating", "reviewer_name", "comment"]
        labels = {"reviewer_name": "Your first name", "comment": "Comments (optional)"}
        widgets = {"comment": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        translate_form(self)


# ---------------------------------------------------------------------------
# Technician (field) forms
# ---------------------------------------------------------------------------
class FieldJobForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = FieldJob
        fields = ["service_type", "customer_name", "customer_phone", "customer_email", "town", "location_detail",
                  "description", "assessment"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3}), "assessment": forms.Textarea(attrs={"rows": 3})}
        help_texts = {"customer_email": "Optional. If given, the customer gets the invoice and receipt by email."}

    def __init__(self, *a, professional=None, **k):
        super().__init__(*a, **k)
        towns = Town.objects.select_related("region")
        if professional is not None:
            towns = towns.filter(region__country=professional.employee.country)
            area_towns = list(professional.areas.values_list("town_id", flat=True))
            if area_towns and not self.initial.get("town"):
                self.initial["town"] = area_towns[0]
            if professional.profession == "plumber":
                self.initial.setdefault("service_type", "plumbing")
            elif professional.profession == "electrician":
                self.initial.setdefault("service_type", "electrical")
        self.fields["town"].queryset = towns.order_by("region__name", "name")
        self.fields["town"].label_from_instance = lambda t: f"{t.name} — {t.region.name}"


class JobLineForm(forms.Form):
    description = forms.CharField(max_length=300, required=False,
                                  widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. Replace faulty socket"}))
    quantity = forms.DecimalField(min_value=Decimal("0.01"), max_digits=10, decimal_places=2, required=False, initial=1,
                                  widget=forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "inputmode": "decimal", "placeholder": "Qty"}))
    unit = forms.CharField(max_length=20, required=False, initial="lot", widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Unit"}))
    unit_price = forms.DecimalField(min_value=Decimal("0"), max_digits=14, decimal_places=2, required=False,
                                    widget=forms.NumberInput(attrs={"class": "form-control", "step": "0.01", "inputmode": "decimal",
                                                                    "placeholder": "Price each"}))

    def clean(self):
        d = super().clean()
        if d.get("description") and (d.get("unit_price") is None or not d.get("quantity")):
            raise forms.ValidationError("Give a quantity and price for each line.")
        return d


JobLineFormSet = formset_factory(JobLineForm, extra=4, max_num=15)


def lines_from(formset):
    return [(f.cleaned_data["description"], f.cleaned_data["quantity"], f.cleaned_data.get("unit") or "lot",
             f.cleaned_data["unit_price"]) for f in formset.forms if f.cleaned_data.get("description")]


class CompletionForm(forms.Form):
    note = forms.CharField(label="What was done", widget=forms.Textarea(attrs={"rows": 3, "class": "form-control"}))
    photo = forms.ImageField(label="Photo of the finished work (optional)", required=False, validators=[validate_image_upload],
                             widget=forms.ClearableFileInput(attrs={"class": "form-control", "accept": "image/*", "capture": "environment"}))


# ---------------------------------------------------------------------------
# Office forms
# ---------------------------------------------------------------------------
class ProfessionalForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Professional
        fields = ["employee", "display_name", "profession", "photo", "headline", "bio", "years_experience", "skills", "call_phone",
                  "whatsapp_phone", "consent_given", "is_approved", "is_listed", "pay_type", "pay_rate", "mpesa_phone"]
        widgets = {"bio": forms.Textarea(attrs={"rows": 4}), "skills": forms.CheckboxSelectMultiple}

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        from apps.employees.models import Employee
        taken = Professional.objects.exclude(pk=self.instance.pk).values_list("employee_id", flat=True)
        self.fields["employee"].queryset = Employee.objects.filter(is_archived=False).exclude(pk__in=taken).order_by("full_name")
        self.fields["employee"].help_text = "Only Kelhonic employees can be listed. Add the person under Employees first."
        self.fields["skills"].queryset = Skill.objects.filter(is_active=True)
        self.fields["skills"].required = False

    def clean(self):
        d = super().clean()
        if d.get("is_approved") and d.get("is_listed") and not d.get("consent_given"):
            self.add_error("consent_given", "Record the employee's consent before publishing their profile.")
        return d


class ServiceAreaForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ServiceArea
        fields = ["town", "neighbourhoods", "radius_km"]

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.fields["town"].queryset = Town.objects.select_related("region", "region__country").order_by("region__country__name", "region__name", "name")
        self.fields["town"].label_from_instance = lambda t: f"{t.name} — {t.region.name}, {t.region.country.code}"


ServiceAreaFormSet = forms.inlineformset_factory(Professional, ServiceArea, form=ServiceAreaForm, extra=2, can_delete=True)


class TownForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Town
        fields = ["region", "name", "is_neighbourhood", "latitude", "longitude"]
        help_texts = {"latitude": "Click the map to set the position.", "longitude": ""}

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.fields["region"].queryset = self.fields["region"].queryset.select_related("country").order_by("country__name", "name")
        self.fields["region"].label_from_instance = lambda r: f"{r.name} ({r.country.name})"
        for f in ("latitude", "longitude"):
            self.fields[f].widget.attrs["data-map-pick"] = f


class ApproveJobForm(forms.Form):
    warranty_months = forms.IntegerField(label="Workmanship warranty (months)", min_value=0, max_value=120, required=False,
                                         widget=forms.NumberInput(attrs={"class": "form-control"}))
    tax_rate = forms.DecimalField(label="Tax rate (%)", min_value=0, max_value=100, decimal_places=2,
                                  widget=forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}))
    discount = forms.DecimalField(min_value=0, decimal_places=2, initial=0, required=False,
                                  widget=forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}))
    allow_work_before_payment = forms.BooleanField(required=False, label="Allow work to start before full payment (trusted client only)")
    office_note = forms.CharField(required=False, label="Note to the technician",
                                  widget=forms.Textarea(attrs={"rows": 2, "class": "form-control"}))


class PayoutPaidForm(forms.Form):
    method = forms.CharField(max_length=40, initial="M-Pesa", widget=forms.TextInput(attrs={"class": "form-control"}))
    reference = forms.CharField(max_length=100, label="Transaction reference", widget=forms.TextInput(attrs={"class": "form-control"}))


# ---------------------------------------------------------------------------
# Verification, self-service profile, dispatch and progress
# ---------------------------------------------------------------------------
class QualificationForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Qualification
        fields = ["kind", "title", "issuer", "number", "issued_on", "expires_on", "document", "show_publicly"]
        widgets = {"issued_on": forms.DateInput(attrs={"type": "date"}), "expires_on": forms.DateInput(attrs={"type": "date"})}

    def clean(self):
        d = super().clean()
        if d.get("issued_on") and d.get("expires_on") and d["expires_on"] < d["issued_on"]:
            self.add_error("expires_on", "The expiry date is before the issue date.")
        if d.get("issued_on") and d["issued_on"] > timezone.localdate():
            self.add_error("issued_on", "The issue date can't be in the future.")
        return d


class MyProfileForm(BootstrapFormMixin, forms.ModelForm):
    """What a technician may change about their own public profile."""
    class Meta:
        model = Professional
        fields = ["headline", "bio", "years_experience", "whatsapp_phone", "skills"]
        widgets = {"bio": forms.Textarea(attrs={"rows": 4}), "skills": forms.CheckboxSelectMultiple}

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        p = self.instance
        trades = {"electrician": ["electrical", "both"], "plumber": ["plumbing", "both"]}.get(p.profession, ["electrical", "plumbing", "both"])
        self.fields["skills"].queryset = Skill.objects.filter(is_active=True, trade__in=trades)
        self.fields["skills"].required = False


class DispatchForm(BootstrapFormMixin, forms.ModelForm):
    """Office creates a job and assigns it to a technician."""
    scheduled_for = forms.DateTimeField(label="Visit time (optional)", required=False,
                                        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
                                        input_formats=["%Y-%m-%dT%H:%M"])
    professional = forms.ModelChoiceField(label="Technician", queryset=Professional.objects.none())

    class Meta:
        model = FieldJob
        fields = ["service_type", "customer_name", "customer_phone", "customer_email", "town", "location_detail",
                  "description", "office_note"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3}), "office_note": forms.Textarea(attrs={"rows": 2})}
        labels = {"office_note": "Note to the technician"}

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.fields["town"].queryset = Town.objects.select_related("region", "region__country").order_by(
            "region__country__name", "region__name", "name")
        self.fields["town"].label_from_instance = lambda t: f"{t.name} — {t.region.name}, {t.region.country.code}"
        self.fields["professional"].queryset = Professional.objects.filter(is_approved=True).select_related("employee").order_by("display_name")
        self.fields["professional"].label_from_instance = lambda p: f"{p.display_name} ({p.get_profession_display()}) — {p.get_live_status_display()}"
        self.order_fields(["professional", "scheduled_for"])

    def clean_scheduled_for(self):
        v = self.cleaned_data.get("scheduled_for")
        if v and v < timezone.now() - timedelta(minutes=5):
            raise forms.ValidationError("Choose a time in the future.")
        return v

    def clean(self):
        d = super().clean()
        p, st = d.get("professional"), d.get("service_type")
        if p and st and ((st == "electrical" and not p.does_electrical) or (st == "plumbing" and not p.does_plumbing)):
            self.add_error("professional", f"{p.display_name} doesn't do {st} work.")
        return d


class AssessmentForm(forms.Form):
    assessment = forms.CharField(label="What you found and what needs doing",
                                 widget=forms.Textarea(attrs={"rows": 3, "class": "form-control"}))


class JobUpdateForm(forms.Form):
    kind = forms.ChoiceField(label="Type", choices=[(k, l) for k, l in JobUpdate.Kind.choices if k in ("progress", "photo", "materials", "issue", "note")],
                             initial="progress", widget=forms.Select(attrs={"class": "form-select"}))
    text = forms.CharField(label="Update", required=False, widget=forms.Textarea(attrs={"rows": 2, "class": "form-control"}))
    photo = forms.ImageField(label="Photo (optional)", required=False, validators=[validate_image_upload],
                             widget=forms.ClearableFileInput(attrs={"class": "form-control", "accept": "image/*", "capture": "environment"}))
    visible_to_customer = forms.BooleanField(label="Customer can see this on their job card", required=False, initial=True)


class ScheduleForm(forms.Form):
    scheduled_for = forms.DateTimeField(label="Visit time", required=False,
                                        widget=forms.DateTimeInput(attrs={"type": "datetime-local", "class": "form-control"},
                                                                   format="%Y-%m-%dT%H:%M"), input_formats=["%Y-%m-%dT%H:%M"])


class CardApproveForm(forms.Form):
    name = forms.CharField(label=_l("Your name"), max_length=120, widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "name"}))


class CardSignoffForm(forms.Form):
    name = forms.CharField(label=_l("Your name"), max_length=120, widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "name"}))
    note = forms.CharField(label=_l("Comments (optional)"), required=False, max_length=1000,
                           widget=forms.Textarea(attrs={"rows": 2, "class": "form-control"}))


class CardProblemForm(forms.Form):
    name = forms.CharField(label=_l("Your name"), max_length=120, widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "name"}))
    problem = forms.CharField(label=_l("What's wrong?"), max_length=1500, widget=forms.Textarea(attrs={"rows": 3, "class": "form-control"}))


class JobRequestForm(HoneypotMixin, BootstrapFormMixin, forms.Form):
    """Public "Request a technician now" form. Location comes from the phone or a pin on the map."""
    service_type = forms.ChoiceField(label=_l("What do you need?"), widget=forms.RadioSelect,
                                     choices=[("electrical", _l("Electrician")), ("plumbing", _l("Plumber"))])
    description = forms.CharField(label=_l("What's wrong?"), max_length=1000,
                                  widget=forms.Textarea(attrs={"rows": 3, "placeholder": _l("e.g. No power in the kitchen sockets since this morning")}))
    location_detail = forms.CharField(label=_l("Estate, street or landmark"), max_length=250,
                                      help_text=_l("So the technician finds you, e.g. 'Blue gate opposite Tower Sacco'."))
    customer_name = forms.CharField(label=_l("Your name"), max_length=150)
    customer_phone = forms.CharField(label=_l("Phone number"), max_length=30,
                                     help_text=_l("The technician calls this number when they accept."))
    customer_email = forms.EmailField(label=_l("Email (optional)"), required=False,
                                      help_text=_l("We email you updates and your job card."))
    lat = forms.DecimalField(widget=forms.HiddenInput, required=False, max_digits=12, decimal_places=8)
    lng = forms.DecimalField(widget=forms.HiddenInput, required=False, max_digits=12, decimal_places=8)
    acc = forms.IntegerField(widget=forms.HiddenInput, required=False)
    consent = forms.BooleanField(required=True, label=_l("I agree that Kelhonic and the technician who accepts may use these "
                                                          "details and my location to come and help me."))
    when = forms.ChoiceField(label=_l("When?"), widget=forms.RadioSelect, initial="now", required=False,
                             choices=[("now", _l("Now")), ("later", _l("Book for later"))])
    booking_day = forms.ChoiceField(label=_l("Day"), required=False)
    booking_slot = forms.ChoiceField(label=_l("Time"), required=False)
    price_guide = forms.IntegerField(required=False, widget=forms.HiddenInput)
    referral_code = forms.CharField(label=_l("Referral code (optional)"), max_length=20, required=False,
                                    help_text=_l("Got a code from a friend? First-time customers get a discount on their first job."))
    rebook = forms.UUIDField(required=False, widget=forms.HiddenInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from django.conf import settings as dj_settings

        from .dispatch import booking_days
        self.fields["booking_day"].choices = [("", _l("Choose a day"))] + [(d.isoformat(), label) for d, label in booking_days()]
        self.fields["booking_slot"].choices = [("", _l("Choose a time"))] + [
            (str(n), f"{a}–{b}") for n, (a, b) in enumerate(dj_settings.REQUEST_NOW["booking_slots"])]
        for name in ("booking_day", "booking_slot"):
            self.fields[name].widget.attrs["class"] = "form-select"

    def clean_customer_phone(self):
        v = self.cleaned_data["customer_phone"]
        digits = "".join(c for c in v if c.isdigit())
        if not 9 <= len(digits) <= 15:
            raise forms.ValidationError(_l("Enter a phone number we can call, e.g. 0712 345 678."))
        return v.strip()

    def clean_referral_code(self):
        return (self.cleaned_data.get("referral_code") or "").strip().upper().replace(" ", "")

    def clean(self):
        data = super().clean()
        if data.get("lat") is None or data.get("lng") is None:
            raise forms.ValidationError(_l("Tap 'Use my location', or tap the map where you are, so we can find the nearest technician."))
        data["slot"] = None
        if data.get("when") == "later":
            from datetime import date

            from .dispatch import slot_bounds, slot_ok
            day, idx = data.get("booking_day"), data.get("booking_slot")
            if not day:
                self.add_error("booking_day", _l("Choose the day you want the technician to come."))
            if idx in (None, ""):
                self.add_error("booking_slot", _l("Choose a time."))
            if day and idx not in (None, ""):
                d, n = date.fromisoformat(day), int(idx)
                if not slot_ok(d, n):
                    self.add_error("booking_slot", _l("That time has passed or is too soon. Choose a later time."))
                else:
                    data["slot"] = slot_bounds(d, n)
        return data
