from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.sitemaps.views import sitemap
from django.templatetags.static import static as static_url
from django.conf.urls.i18n import i18n_patterns
from apps.quotations import views as quote_views
from django.urls import include, path
from django.views.generic import RedirectView


class FaviconRedirect(RedirectView):
    """Looks the hashed file name up per request, so commands like `migrate` work before `collectstatic`."""

    def get_redirect_url(self, *args, **kwargs):
        return static_url("images/favicon.ico")

from apps.portal import views as portal_views
from config.admin_security import secure_admin_site
from apps.website.sitemaps import sitemaps

admin.site.site_header = "Kelhonic Power & Plumbing — Back Office"
admin.site.site_title = "Kelhonic Back Office"
admin.site.index_title = "Administration"
secure_admin_site(admin.site)

urlpatterns = [
    path("favicon.ico", FaviconRedirect.as_view(permanent=True)),
    path(settings.ADMIN_URL, admin.site.urls),
    path("dashboard/", include("apps.network.urls_dash")),
    path("dashboard/", include("apps.callcenter.urls_dash")),
    path("dashboard/", include("apps.care.urls_dash")),
    path("dashboard/", include("apps.finance.urls_dash")),
    path("dashboard/", include("apps.security.urls")),
    path("dashboard/", include("apps.etims.urls")),
    path("dashboard/", include("apps.visitors.urls")),
    path("dashboard/", include("apps.stock.urls")),
    path("dashboard/", include("apps.care.urls_contracts")),
    path("dashboard/", include("apps.privacy.urls_dash")),
    path("dashboard/", include("apps.dashboard.urls")),
    path("portal/", include("apps.portal.urls")),
    path("quote/<str:token>/", quote_views.quote_sign, name="quote_sign"),
    path("pay/", portal_views.pay_lookup, name="pay_invoice"),
    path("assistant/", include("apps.chatbot.urls")),
    path("", include("apps.notifications.urls")),
    path("healthz/", __import__("apps.security.views", fromlist=["healthz"]).healthz, name="healthz"),
    path("payments/mpesa/b2c/<str:secret>/<str:kind>/", __import__("apps.finance.views_mpesa", fromlist=["b2c_callback"]).b2c_callback,
         name="mpesa_b2c_callback"),
    path(".well-known/assetlinks.json", __import__("apps.core.views_android", fromlist=["assetlinks"]).assetlinks, name="assetlinks"),
    path("sitemap.xml", sitemap, {"sitemaps": sitemaps}, name="sitemap"),
]

# Public website: English at /, Kiswahili at /sw/.
urlpatterns += i18n_patterns(
    path("request-quote/", include("apps.enquiries.urls")),
    path("call-me/", include("apps.callcenter.urls")),
    path("", include("apps.care.urls")),
    path("careers/", include("apps.careers.urls")),
    path("services/", include("apps.services.urls")),
    path("projects/", include("apps.projects.urls")),
    path("tips/", include("apps.blog.urls")),
    path("", include("apps.network.urls")),
    path("", include("apps.privacy.urls")),
    path("", include("apps.website.urls")),
    prefix_default_language=False,
)

handler400 = "apps.core.views.bad_request"
handler404 = "apps.core.views.page_not_found"
handler500 = "apps.core.views.server_error"
handler403 = "apps.core.views.permission_denied"

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
elif settings.SERVE_MEDIA:
    # Hosts with no web server in front (Render, Railway): Django serves public uploads itself. Private files
    # (CVs, signed quotes, job photos) live in PRIVATE_MEDIA_ROOT and are only ever served by permission-checked views.
    from django.urls import re_path
    from django.views.static import serve
    urlpatterns += [re_path(r"^media/(?P<path>.*)$", serve, {"document_root": settings.MEDIA_ROOT})]
