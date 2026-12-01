"""Digital Asset Links for the Android app (Trusted Web Activity): proves the Play Store app and this site belong
together, so the app opens the site full-screen without a browser bar. Set ANDROID_PACKAGE_NAME and
ANDROID_SHA256_FINGERPRINTS in the hosting settings after building the app."""
from django.conf import settings
from django.http import Http404, JsonResponse


def assetlinks(request):
    if not settings.ANDROID_PACKAGE_NAME or not settings.ANDROID_SHA256_FINGERPRINTS:
        raise Http404
    data = [{
        "relation": ["delegate_permission/common.handle_all_urls"],
        "target": {"namespace": "android_app", "package_name": settings.ANDROID_PACKAGE_NAME,
                   "sha256_cert_fingerprints": settings.ANDROID_SHA256_FINGERPRINTS},
    }]
    resp = JsonResponse(data, safe=False)
    resp["Cache-Control"] = "public, max-age=3600"
    return resp
