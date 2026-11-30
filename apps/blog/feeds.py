"""RSS feed of tips & advice articles (/tips/feed/), so readers and search engines see new articles fast."""
from django.contrib.syndication.views import Feed
from django.urls import reverse
from django.utils.translation import gettext as _

from apps.core.models import WebsiteSetting

from .models import Post


class LatestTipsFeed(Feed):
    def title(self):
        return _("Tips & advice") + " | " + WebsiteSetting.load().short_name

    def link(self):
        return reverse("blog:list")

    def description(self):
        return _("Electrical, solar and plumbing tips from Kelhonic technicians.")

    def items(self):
        return Post.objects.live()[:20]

    def item_title(self, item):
        return item.title

    def item_description(self, item):
        return item.excerpt

    def item_pubdate(self, item):
        return item.published_at

    def item_updateddate(self, item):
        return item.updated_at

    def item_categories(self, item):
        return [item.get_category_display()]
