from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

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
