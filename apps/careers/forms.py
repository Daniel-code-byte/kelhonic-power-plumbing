from django import forms

from apps.core.forms import BootstrapFormMixin, HoneypotMixin, translate_form

from .models import JobApplication


class JobApplicationForm(BootstrapFormMixin, HoneypotMixin, forms.ModelForm):
    consent = forms.BooleanField(
        required=True,
        label="I consent to my personal data being processed for recruitment purposes, in line with the Privacy Policy.",
        error_messages={"required": "Consent is required to process your application."},
    )
    age_confirmed = forms.BooleanField(
        required=True, label="I am 18 or older.",
        error_messages={"required": "We can only consider applications from people aged 18 or older."},
    )

    class Meta:
        model = JobApplication
        fields = ["full_name", "email", "phone", "country", "professional_experience", "qualifications", "cv", "cover_letter"]
        widgets = {
            "professional_experience": forms.Textarea(attrs={"rows": 4, "placeholder": "Roles held, years in each and key responsibilities."}),
            "qualifications": forms.Textarea(attrs={"rows": 3, "placeholder": "Certificates, diplomas, degrees and trade licences."}),
            "cover_letter": forms.Textarea(attrs={"rows": 5}),
            "cv": forms.ClearableFileInput(attrs={"accept": ".pdf,.doc,.docx", "data-max-mb": "10"}),
            "phone": forms.TextInput(attrs={"inputmode": "tel", "autocomplete": "tel"}),
        }
        labels = {"cv": "CV / résumé"}

    def __init__(self, *args, vacancy=None, **kwargs):
        self.vacancy = vacancy
        super().__init__(*args, **kwargs)
        self.fields["country"].choices = [("", "Select country")] + list(self.fields["country"].choices)[1:]
        self.fields["cv"].help_text = "PDF, DOC or DOCX, max 10 MB."
        translate_form(self)

    def clean_phone(self):
        phone = self.cleaned_data["phone"].strip()
        if not 9 <= len("".join(c for c in phone if c.isdigit())) <= 15:
            raise forms.ValidationError("Enter a valid phone number.")
        return phone

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if self.vacancy and JobApplication.objects.filter(
            vacancy=self.vacancy, email__iexact=email, is_archived=False
        ).exists():
            raise forms.ValidationError("An application with this email has already been received for this position.")
        return email
