from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("apps.sales.shop_urls")),  # public Shop page (front page)
    path("", include("apps.accounts.urls")),
    path("dashboard/", include("apps.dashboard.urls")),
    path("inventory/", include("apps.inventory.urls")),
    path("notifications/", include("apps.notifications.urls")),
    path("settings/store/", include("apps.store.urls")),
    path("sales/", include("apps.sales.urls")),
    path("accounting/", include("apps.accounting.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
elif settings.SERVE_FILES:
    # Installed system (DEBUG off): serve collected static files and uploads.
    def serve_fresh(request, path, document_root=None):
        # "no-cache" = the browser may keep a copy but must ask first, so an
        # update (new style.css, new icons) shows on the next page load
        # instead of an old cached file. Unchanged files answer 304 (tiny).
        response = serve(request, path, document_root=document_root)
        response["Cache-Control"] = "no-cache"
        return response

    urlpatterns += [
        re_path(r"^static/(?P<path>.*)$", serve_fresh, {"document_root": settings.STATIC_ROOT}),
        re_path(r"^media/(?P<path>.*)$", serve_fresh, {"document_root": settings.MEDIA_ROOT}),
    ]
