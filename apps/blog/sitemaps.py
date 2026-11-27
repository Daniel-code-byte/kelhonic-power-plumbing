from django.contrib.sitemaps import Sitemap

from .models import Post


class PostSitemap(Sitemap):
    i18n = True
    alternates = True
    x_default = True
    priority = 0.6
    changefreq = "monthly"

    def items(self):
        return Post.objects.live()

    def lastmod(self, obj):
        return obj.updated_at
