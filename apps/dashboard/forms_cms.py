"""Content management forms (Phase 5)."""
from django import forms

from apps.careers.models import JobApplication, JobVacancy
from apps.core.forms import BootstrapFormMixin
from apps.core.models import CoreValue, CountryConfiguration, WebsiteSetting
from apps.projects.models import ProjectImage
from apps.services.models import Service, ServiceCategory
from apps.website.models import (FAQ, Accreditation, ClientLogo, CompanyStat, Industry, LegalPage, PageHero, TeamMember,
                                 Testimonial)

DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
TA = lambda r=3: forms.Textarea(attrs={"rows": r})  # noqa: E731


class ClearableImageMixin:
    """Bootstrap-styled file inputs keep Django's 'clear' checkbox for image deletion."""


SITE_SECTIONS = {
    "identity": ("Identity & branding", ["company_name", "short_name", "parent_company", "parent_company_url", "motto",
                                         "slogan", "logo", "logo_light", "favicon", "registration_number", "kra_pin"]),
    "homepage": ("Homepage", ["hero_heading", "hero_subheading", "hero_image", "intro_heading", "intro_text", "intro_image",
                              "cta_heading", "cta_text"]),
    "about": ("About Us", ["about_overview", "about_background", "mission", "vision", "business_approach",
                           "quality_assurance", "health_safety", "expansion_vision", "about_image"]),
    "contact": ("Contact, social & footer", ["primary_phone", "secondary_phone", "whatsapp_number", "primary_email", "support_email",
                                             "notification_emails", "receipt_copy_emails", "linkedin_url", "facebook_url", "x_url", "instagram_url",
                                             "youtube_url", "tiktok_url", "footer_text"]),
    "network": ("Technician network", ["availability_expiry_hours", "max_search_radius_km", "default_warranty_months"]),
    "calldesk": ("Call desk hours", ["callback_open_time", "callback_close_time", "callback_days", "callback_target_minutes"]),
    "kiswahili": ("Kiswahili text", ["slogan_sw", "motto_sw", "hero_heading_sw", "hero_subheading_sw", "intro_heading_sw", "intro_text_sw", "cta_heading_sw", "cta_text_sw", "about_overview_sw", "about_background_sw", "mission_sw", "vision_sw", "business_approach_sw", "quality_assurance_sw", "health_safety_sw", "expansion_vision_sw"]),
}


_LONG_TEXT = {"hero_subheading", "intro_text", "cta_text", "about_overview", "about_background", "mission", "vision",
              "business_approach", "quality_assurance", "health_safety", "expansion_vision", "footer_text", "notification_emails",
              "hero_subheading_sw", "intro_text_sw", "cta_text_sw", "about_overview_sw", "about_background_sw", "mission_sw",
              "vision_sw", "business_approach_sw", "quality_assurance_sw", "health_safety_sw", "expansion_vision_sw",
              "receipt_copy_emails"}


class _SiteSettingsBase(BootstrapFormMixin, forms.ModelForm):
    pass


def site_section_form(section):
    _, fields = SITE_SECTIONS[section]
    return forms.modelform_factory(WebsiteSetting, form=_SiteSettingsBase, fields=fields,
                                   widgets={f: TA(4) for f in fields if f in _LONG_TEXT})


class CountryContactForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = CountryConfiguration
        fields = ["office_label", "office_established", "address", "phone", "phone_secondary", "email", "whatsapp", "operating_hours",
                  "map_embed_url", "tax_label", "default_tax_rate"]
        widgets = {"address": TA(2), "operating_hours": TA(3)}
        labels = {"office_established": "Office officially established (show address publicly)"}


class ServiceCategoryForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ServiceCategory
        fields = ["name", "short_title", "tagline", "short_description", "description", "scope_of_work", "benefits",
                  "applications", "icon", "image", "image_alt", "meta_description", "order", "is_active",
                  "name_sw", "short_title_sw", "tagline_sw", "short_description_sw", "description_sw"]
        widgets = {"short_description": TA(2), "description": TA(6), "scope_of_work": TA(5), "benefits": TA(4),
                   "applications": TA(4), "short_description_sw": TA(2), "description_sw": TA(6)}


class ServiceItemForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Service
        fields = ["name", "description", "order", "is_active"]


ServiceItemFormSet = forms.inlineformset_factory(ServiceCategory, Service, form=ServiceItemForm, extra=2, can_delete=True)


class IndustryForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Industry
        fields = ["name", "icon", "summary", "description", "typical_work", "image", "enquiry_project_type", "order", "is_published",
                  "name_sw", "summary_sw", "description_sw"]
        widgets = {"description": TA(4), "typical_work": TA(4)}


class FAQForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = FAQ
        fields = ["question", "answer", "category", "order", "is_published", "question_sw", "answer_sw"]
        widgets = {"answer": TA(4)}


class TestimonialForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Testimonial
        fields = ["client_name", "client_role", "organisation", "quote", "photo", "project", "client_approved", "is_published", "order"]
        widgets = {"quote": TA(4)}
        labels = {"client_approved": "The client has given written approval to publish this"}

    def clean(self):
        data = super().clean()
        if data.get("is_published") and not data.get("client_approved"):
            self.add_error("is_published", "Only testimonials approved by the client can be published.")
        return data


class TeamMemberForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = TeamMember
        fields = ["group", "full_name", "role", "photo", "bio", "phone", "show_phone", "email", "show_email",
                  "website_url", "linkedin_url", "order", "is_published"]
        widgets = {"bio": TA(6)}


class OfficeForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        from apps.core.models import Office as _Office
        model = _Office
        fields = ["name", "kind", "country", "town", "address", "photo", "phone", "phone_secondary", "email", "operating_hours",
                  "latitude", "longitude", "directions_query", "map_embed_url", "google_review_url", "display_order", "is_published"]
        widgets = {"address": TA(3), "operating_hours": TA(3)}

    def clean_google_review_url(self):
        from apps.network.reviews import valid_google_review_url
        url = (self.cleaned_data.get("google_review_url") or "").strip()
        if url and not valid_google_review_url(url):
            raise forms.ValidationError("Use the review link from your Google Business Profile (a g.page or google.com link).")
        return url


class PostForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        from apps.blog.models import Post as _Post
        model = _Post
        fields = ["title", "category", "excerpt", "cover_image", "body", "published_at", "is_published"]
        widgets = {"body": forms.Textarea(attrs={"rows": 14}), "published_at": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")}


class ClientLogoForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ClientLogo
        fields = ["name", "logo", "website", "permission_given", "order", "is_published"]
        labels = {"permission_given": "The client has agreed to have their logo shown"}

    def clean(self):
        data = super().clean()
        if data.get("is_published") and not data.get("permission_given"):
            self.add_error("is_published", "Only show logos of clients who have agreed to be listed.")
        return data


class CompanyStatForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = CompanyStat
        fields = ["value", "prefix", "suffix", "label", "label_sw", "icon", "order", "is_published"]
        help_texts = {"value": "Use a real figure you can back up, e.g. 120."}


class AccreditationForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Accreditation
        fields = ["name", "issuer", "reference", "show_reference", "badge", "valid_until", "order", "is_published"]
        widgets = {"valid_until": forms.DateInput(attrs={"type": "date"})}


class PageHeroForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = PageHero
        fields = ["page", "image"]
        labels = {"page": "Page", "image": "Background picture"}


class CoreValueForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = CoreValue
        fields = ["title", "description", "icon", "order", "is_active", "title_sw", "description_sw"]
        widgets = {"description": TA(2)}


class LegalPageForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = LegalPage
        fields = ["title", "effective_date", "body"]
        widgets = {"effective_date": DATE, "body": TA(24)}


class GalleryImageForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = ProjectImage
        fields = ["image", "caption", "kind", "is_public"]


class VacancyForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = JobVacancy
        fields = ["title", "department", "employment_type", "country", "work_location", "summary", "description",
                  "responsibilities", "requirements", "deadline", "is_published"]
        widgets = {"deadline": DATE, "description": TA(5), "responsibilities": TA(5), "requirements": TA(5)}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["country"].queryset = CountryConfiguration.objects.active()


class ApplicationReviewForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = JobApplication
        fields = ["status", "interview_notes"]
        widgets = {"interview_notes": TA(5)}


class PriceGuideForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        from apps.network.models import PriceGuide as _PriceGuide
        model = _PriceGuide
        fields = ["country", "service_type", "task", "min_price", "max_price", "note", "order", "is_published", "task_sw", "note_sw"]
        labels = {"min_price": "Lowest typical price", "max_price": "Highest typical price",
                  "is_published": "Show on the website and the request form"}
        help_texts = {"min_price": "In the country's currency. Customers see this as a guide; the technician confirms the price on site."}


class RateRuleForm(BootstrapFormMixin, forms.ModelForm):
    day_choices = forms.MultipleChoiceField(label="Days", choices=[(str(d), n) for d, n in
                                                                   [(0, "Monday"), (1, "Tuesday"), (2, "Wednesday"), (3, "Thursday"),
                                                                    (4, "Friday"), (5, "Saturday"), (6, "Sunday")]],
                                            widget=forms.CheckboxSelectMultiple, help_text="Overnight rates count from the day they start.")

    class Meta:
        from apps.network.models import RateRule as _RateRule
        model = _RateRule
        fields = ["name", "percent", "start_time", "end_time", "country", "is_active", "name_sw"]
        widgets = {"start_time": forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
                   "end_time": forms.TimeInput(attrs={"type": "time"}, format="%H:%M")}
        labels = {"is_active": "Charge this rate (customers see it before they confirm)", "percent": "Extra charge (%)"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["day_choices"].initial = [d for d in (self.instance.days or "").split(",") if d] if self.instance.pk \
            else ["0", "1", "2", "3", "4", "5", "6"]
        # put the days after the times
        order = ["name", "percent", "day_choices", "start_time", "end_time", "country", "is_active", "name_sw"]
        self.order_fields(order)

    def clean(self):
        d = super().clean()
        if d.get("start_time") and d.get("end_time") and d["start_time"] == d["end_time"]:
            self.add_error("end_time", "The end time must be different from the start time.")
        return d

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.days = ",".join(sorted(self.cleaned_data["day_choices"]))
        if commit:
            obj.save()
        return obj
