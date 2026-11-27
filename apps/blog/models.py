from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from apps.core.models import TimeStampedModel
from apps.core.validators import validate_image_upload


class PostQuerySet(models.QuerySet):
    def live(self):
        return self.filter(is_published=True, published_at__lte=timezone.now())


class Post(TimeStampedModel):
    class Category(models.TextChoices):
        ELECTRICAL = "electrical", "Electrical"
        POWER = "power", "Power & solar"
        PLUMBING = "plumbing", "Plumbing"
        DRAINAGE = "drainage", "Drainage"
        SAFETY = "safety", "Safety"
        COMPANY = "company", "Company news"

    title = models.CharField(max_length=160)
    slug = models.SlugField(max_length=180, unique=True, blank=True)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.ELECTRICAL)
    excerpt = models.CharField(max_length=260, help_text="One or two sentences shown on the list and in Google results.")
    cover_image = models.ImageField(upload_to="blog/", blank=True, validators=[validate_image_upload])
    body = models.TextField(help_text="Plain text. Blank lines start new paragraphs; '## ' starts a heading; lines starting with '- ' make a bullet list.")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    published_at = models.DateTimeField(default=timezone.now, help_text="Set a future date to schedule the article.")
    is_published = models.BooleanField(default=True)

    objects = PostQuerySet.as_manager()

    class Meta:
        ordering = ["-published_at"]
        verbose_name = "article"

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.title)[:170] or "article"
            slug, n = base, 2
            while Post.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug, n = f"{base}-{n}", n + 1
            self.slug = slug
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("blog:detail", args=[self.slug])

    @property
    def blocks(self):
        out = []
        for chunk in [c.strip() for c in self.body.replace("\r\n", "\n").split("\n\n") if c.strip()]:
            if chunk.startswith("## "):
                out.append({"type": "h", "text": chunk[3:].strip()})
            elif all(line.strip().startswith("- ") for line in chunk.splitlines()):
                out.append({"type": "ul", "items": [line.strip()[2:] for line in chunk.splitlines()]})
            else:
                out.append({"type": "p", "text": chunk})
        return out

    @property
    def reading_minutes(self):
        return max(1, round(len(self.body.split()) / 200))
