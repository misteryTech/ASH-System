from django.urls import path

from . import shop_views

app_name = "shop"

urlpatterns = [
    path("", shop_views.shop_view, name="home"),
    path("shop/order/", shop_views.place_order_view, name="place_order"),
    path("queue/", shop_views.queue_display_view, name="queue_display"),
    path("queue/state/", shop_views.queue_state_view, name="queue_state"),
    path("queue/qr.png", shop_views.queue_qr_view, name="queue_qr"),
    path("shop/order/<str:token>/", shop_views.order_view, name="order"),
    path("shop/order/<str:token>/barcode.png", shop_views.order_barcode_view, name="order_barcode"),
    path("shop/order/<str:token>/status/", shop_views.order_status_view, name="order_status"),
]
