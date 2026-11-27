from django.db import models
from django.urls import reverse
from django.utils.text import slugify

from apps.core.models import TimeStampedModel
from apps.core.utils import split_lines
from apps.core.validators import validate_image_upload


class PublishedQuerySet(models.QuerySet):
    def published(self):
        return self.filter(is_published=True)


class Industry(TimeStampedModel):
    name = models.CharField(max_length=100)
    slug = models.SlugField(max_length=120, unique=True)
    icon = models.CharField(max_length=50, default="building", help_text="Bootstrap Icons name")
    summary = models.CharField(max_length=200)
    description = models.TextField()
    name_sw = models.CharField("Name (Kiswahili)", max_length=100, blank=True)
    summary_sw = models.CharField("Summary (Kiswahili)", max_length=200, blank=True)
    description_sw = models.TextField("Description (Kiswahili)", blank=True)
    typical_work = models.TextField(blank=True, help_text="Typical work for this sector, one per line")
    image = models.ImageField(upload_to="industries/", blank=True, validators=[validate_image_upload])
    enquiry_project_type = models.CharField(
        max_length=20, blank=True, help_text="Pre-selects the project type on the quote form, e.g. 'commercial'"
    )
    order = models.PositiveSmallIntegerField(default=0)
    is_published = models.BooleanField(default=True)

    objects = PublishedQuerySet.as_manager()

    class Meta:
        ordering = ["order", "id"]
        verbose_name_plural = "industries"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    @property
    def typical_work_list(self):
        return split_lines(self.typical_work)

    @property
    def enquiry_url(self):
        url = reverse("enquiries:request")
        return f"{url}?type={self.enquiry_project_type}" if self.enquiry_project_type else url


class FAQ(TimeStampedModel):
    question = models.CharField(max_length=250)
    answer = models.TextField()
    question_sw = models.CharField("Question (Kiswahili)", max_length=250, blank=True)
    answer_sw = models.TextField("Answer (Kiswahili)", blank=True)
    category = models.CharField(max_length=60, default="General")
    order = models.PositiveSmallIntegerField(default=0)
    is_published = models.BooleanField(default=True)

    objects = PublishedQuerySet.as_manager()

    class Meta:
        ordering = ["category", "order", "id"]
        verbose_name = "FAQ"
        verbose_name_plural = "FAQs"

    def __str__(self):
        return self.question


class Testimonial(TimeStampedModel):
    """Only genuine, client-approved testimonials. Never seeded."""

    client_name = models.CharField(max_length=150)
    client_role = models.CharField(max_length=150, blank=True)
    organisation = models.CharField(max_length=150, blank=True)
    quote = models.TextField()
    photo = models.ImageField(upload_to="testimonials/", blank=True, validators=[validate_image_upload],
                              help_text="Optional: client's photo or company logo (only with their permission).")
    project = models.ForeignKey("projects.Project", on_delete=models.SET_NULL, null=True, blank=True)
    client_approved = models.BooleanField(default=False, help_text="Client has given written approval to publish.")
    is_published = models.BooleanField(default=False)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "-created_at"]

    def __str__(self):
        return f"{self.client_name} — {self.organisation}"

    @classmethod
    def public(cls):
        return cls.objects.filter(is_published=True, client_approved=True)


class ContactMessage(TimeStampedModel):
    full_name = models.CharField(max_length=150)
    email = models.EmailField()
    phone = models.CharField(max_length=30, blank=True)
    country = models.CharField(max_length=2, choices=[("KE", "Kenya"), ("NG", "Nigeria"), ("OT", "Other")])
    subject = models.CharField(max_length=200)
    message = models.TextField()
    consent_given = models.BooleanField(default=False)
    is_read = models.BooleanField(default=False, db_index=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.subject} — {self.full_name}"


class LegalPage(TimeStampedModel):
    class Kind(models.TextChoices):
        PRIVACY = "privacy", "Privacy Policy"
        TERMS = "terms", "Terms and Conditions"
        COOKIES = "cookies", "Cookie Policy"
        REFUND = "refund", "Refund Policy"

    kind = models.CharField(max_length=20, choices=Kind.choices, unique=True)
    title = models.CharField(max_length=150)
    body = models.TextField(help_text="Plain text. Blank lines start new paragraphs; lines starting with '## ' become headings.")
    effective_date = models.DateField(null=True, blank=True)

    def __str__(self):
        return self.title

    @property
    def blocks(self):
        """Parse body into heading/paragraph blocks for safe rendering (no raw HTML)."""
        out = []
        for chunk in [c.strip() for c in self.body.split("\n\n") if c.strip()]:
            if chunk.startswith("## "):
                out.append({"type": "h", "text": chunk[3:].strip()})
            elif all(line.strip().startswith("- ") for line in chunk.splitlines()):
                out.append({"type": "ul", "items": [line.strip()[2:] for line in chunk.splitlines()]})
            else:
                out.append({"type": "p", "text": chunk})
        return out


class TeamMember(TimeStampedModel):
    """People (and the co-founding company) shown on the public Our Team page.

    Slots: 1 founder, 2 co-founders, 1 co-founding company, up to 15 team members.
    Managed in Django admin or the staff dashboard.
    """

    class Group(models.TextChoices):
        FOUNDER = "founder", "Founder"
        CO_FOUNDER = "co_founder", "Co-founder"
        COMPANY = "company", "Co-founding company"
        TEAM = "team", "Team member"

    SLOTS = {Group.FOUNDER: 1, Group.CO_FOUNDER: 2, Group.COMPANY: 1, Group.TEAM: 15}
    FOUNDING_GROUPS = (Group.FOUNDER, Group.CO_FOUNDER, Group.COMPANY)

    group = models.CharField("Slot", max_length=20, choices=Group.choices, default=Group.TEAM,
                             help_text="1 founder, 2 co-founders, 1 co-founding company and up to 15 team members.")
    full_name = models.CharField("Name", max_length=150, help_text="Person's full name, or the company name for the co-founding company.")
    role = models.CharField("Role / title", max_length=150,
                            help_text="e.g. Founder & Managing Director, Co-founder & Technical Director, Site Supervisor")
    photo = models.ImageField("Photo / logo", upload_to="team/", blank=True, validators=[validate_image_upload],
                              help_text="Portrait photo (a 4:5 crop such as 800 × 1000 px looks best). For the company, upload its logo.")
    bio = models.TextField("Bio / profile", blank=True, help_text="Blank lines start new paragraphs.")
    phone = models.CharField(max_length=30, blank=True)
    show_phone = models.BooleanField("Show phone on website", default=True)
    email = models.EmailField(blank=True)
    show_email = models.BooleanField("Show email on website", default=False)
    website_url = models.URLField("Website", blank=True, help_text="Mainly for the co-founding company.")
    linkedin_url = models.URLField("LinkedIn profile", blank=True)
    order = models.PositiveSmallIntegerField(default=0, help_text="Order within the team members list (lower first).")
    is_published = models.BooleanField(default=True)

    objects = PublishedQuerySet.as_manager()

    class Meta:
        ordering = ["order", "full_name"]
        verbose_name = "team member"

    def __str__(self):
        return f"{self.full_name} — {self.role}"

    def clean(self):
        from django.core.exceptions import ValidationError
        limit = self.SLOTS.get(self.group)
        if limit is None:
            return
        taken = TeamMember.objects.filter(group=self.group).exclude(pk=self.pk).count()
        if taken >= limit:
            label = self.get_group_display().lower()
            msg = (f"The {label} slot is already filled. Edit the existing entry instead, or delete it first."
                   if limit == 1 else f"All {limit} {label} slots are filled. Delete or move one first.")
            raise ValidationError({"group": msg})

    @classmethod
    def slot_usage(cls):
        counts = {g: 0 for g in cls.SLOTS}
        for g in cls.objects.values_list("group", flat=True):
            if g in counts:
                counts[g] += 1
        return [(cls.Group(g).label, counts[g], limit) for g, limit in cls.SLOTS.items()]

    @property
    def is_company(self):
        return self.group == self.Group.COMPANY

    @property
    def initials(self):
        return "".join(p[0] for p in self.full_name.replace("[", " ").replace("]", " ").split()[:2]).upper()

    @property
    def bio_paragraphs(self):
        return [p.strip() for p in self.bio.replace("\r\n", "\n").split("\n\n") if p.strip()]

    @property
    def public_phone(self):
        return self.phone if self.show_phone else ""

    @property
    def public_email(self):
        return self.email if self.show_email else ""


class PageHero(TimeStampedModel):
    """Background picture for each page's hero section. Pages without an upload use the built-in default picture."""

    class Page(models.TextChoices):
        HOME = "home", "Home"
        ABOUT = "about", "About us"
        TEAM = "team", "Our team"
        SERVICES = "services", "Services"
        PROJECTS = "projects", "Projects"
        INDUSTRIES = "industries", "Industries"
        CAREERS = "careers", "Careers"
        CONTACT = "contact", "Contact us"
        FAQ = "faq", "FAQs"
        QUOTE = "quote", "Request a quote"
        PAY = "pay", "Pay an invoice"
        LEGAL = "legal", "Privacy, terms & cookies"
        TIPS = "tips", "Tips & advice (blog)"

    page = models.CharField(max_length=20, choices=Page.choices, unique=True)
    image = models.ImageField(upload_to="website/hero/", validators=[validate_image_upload],
                              help_text="Landscape photo, at least 1600 × 700 px. It is darkened on the left so the heading stays readable.")

    class Meta:
        ordering = ["page"]
        verbose_name = "page hero picture"

    def __str__(self):
        return f"Hero picture — {self.get_page_display()}"

    @property
    def is_active(self):  # used by the dashboard list's visibility badge
        return True


class ClientLogo(TimeStampedModel):
    """'Trusted by' strip. Only add clients who have agreed to be listed."""

    name = models.CharField(max_length=150)
    logo = models.ImageField(upload_to="clients/logos/", validators=[validate_image_upload],
                             help_text="Transparent PNG or WebP works best.")
    website = models.URLField(blank=True)
    permission_given = models.BooleanField("Client agreed to be listed", default=False)
    order = models.PositiveSmallIntegerField(default=0)
    is_published = models.BooleanField(default=True)

    class Meta:
        ordering = ["order", "name"]
        verbose_name = "client logo"

    def __str__(self):
        return self.name

    @classmethod
    def public(cls):
        return cls.objects.filter(is_published=True, permission_given=True)


class CompanyStat(TimeStampedModel):
    """Animated numbers on the homepage, e.g. 120+ projects completed. Use real, verifiable figures only."""

    value = models.PositiveIntegerField()
    prefix = models.CharField(max_length=5, blank=True, help_text="Shown before the number, e.g. 'KSh'")
    suffix = models.CharField(max_length=10, blank=True, help_text="Shown after the number, e.g. '+', '%', 'yrs'")
    label = models.CharField(max_length=80, help_text="e.g. Projects completed")
    label_sw = models.CharField("Label (Swahili)", max_length=80, blank=True)
    icon = models.CharField(max_length=40, default="check2-circle", help_text="Bootstrap Icons name, e.g. lightning-charge")
    order = models.PositiveSmallIntegerField(default=0)
    is_published = models.BooleanField(default=True)

    objects = PublishedQuerySet.as_manager()

    class Meta:
        ordering = ["order", "id"]
        verbose_name = "company statistic"

    def __str__(self):
        return f"{self.prefix}{self.value}{self.suffix} {self.label}"


class Accreditation(TimeStampedModel):
    """Licences, registrations and certifications (e.g. EPRA licence, NCA registration)."""

    name = models.CharField(max_length=150, help_text="e.g. EPRA Electrical Contractor Licence")
    issuer = models.CharField(max_length=150, help_text="e.g. Energy and Petroleum Regulatory Authority")
    reference = models.CharField("Licence / registration number", max_length=80, blank=True)
    show_reference = models.BooleanField("Show number on website", default=True)
    badge = models.ImageField(upload_to="accreditations/", blank=True, validators=[validate_image_upload],
                              help_text="Logo or badge of the issuing body (optional).")
    valid_until = models.DateField(null=True, blank=True)
    order = models.PositiveSmallIntegerField(default=0)
    is_published = models.BooleanField(default=True)

    objects = PublishedQuerySet.as_manager()

    class Meta:
        ordering = ["order", "name"]

    def __str__(self):
        return self.name

    @property
    def is_current(self):
        from django.utils import timezone
        return not self.valid_until or self.valid_until >= timezone.localdate()

    @classmethod
    def public(cls):
        from django.db.models import Q
        from django.utils import timezone
        return cls.objects.published().filter(Q(valid_until__isnull=True) | Q(valid_until__gte=timezone.localdate()))
