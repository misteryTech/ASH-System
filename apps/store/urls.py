from django.urls import path

from . import views

app_name = "store"

urlpatterns = [
    path("", views.store_settings_view, name="settings"),
    path("shop/", views.shop_page_view, name="shop_page"),
    path("version/", views.version_view, name="version"),
    path("backup/", views.backup_view, name="backup"),
    path("backup/<str:name>/download/", views.backup_download_view, name="backup_download"),
    path("backup/<str:name>/delete/", views.backup_delete_view, name="backup_delete"),
    path("shop/qr/", views.shop_qr_view, name="shop_qr"),
    path("shop/qr/image/", views.shop_qr_image_view, name="shop_qr_image"),
    path("shop/qr/poster/", views.shop_qr_poster_view, name="shop_qr_poster"),
    path("shop/banners/add/", views.banner_form_view, name="banner_add"),
    path("shop/banners/<int:pk>/", views.banner_form_view, name="banner_edit"),
    path("shop/banners/<int:pk>/delete/", views.banner_delete_view, name="banner_delete"),
    path("shop/brands/<int:pk>/remove/", views.shop_brand_remove_view, name="shop_brand_remove"),
    path("shop/payments/add/", views.payment_option_form_view, name="payment_add"),
    path("shop/videos/add/", views.video_form_view, name="video_add"),
    path("shop/videos/<int:pk>/", views.video_form_view, name="video_edit"),
    path("shop/videos/<int:pk>/delete/", views.video_delete_view, name="video_delete"),
    path("shop/payments/<int:pk>/", views.payment_option_form_view, name="payment_edit"),
    path("shop/payments/<int:pk>/delete/", views.payment_option_delete_view, name="payment_delete"),
]
