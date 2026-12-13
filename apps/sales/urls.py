from django.urls import path

from . import return_views, views

app_name = "sales"

urlpatterns = [
    path("credit/", views.credit_list_view, name="credit_list"),
    path("customers/<int:pk>/credit-payment/", views.credit_payment_view, name="credit_payment"),
    path("customers/<int:pk>/credit-history/", views.credit_history_view, name="credit_history"),
    path("customers/<int:pk>/credit-request/", views.credit_request_create_view, name="credit_request_create"),
    path("customers/<int:pk>/credit-limit/", views.credit_limit_set_view, name="credit_limit_set"),
    path("credit/requests/", views.credit_requests_view, name="credit_requests"),
    path("credit/requests/<int:pk>/decide/", views.credit_request_decide_view, name="credit_request_decide"),
    path("credit/requests/<int:pk>/cancel/", views.credit_request_cancel_view, name="credit_request_cancel"),
    path("pos/", views.pos_view, name="pos"),
    path("pos/checkout/", views.checkout_view, name="checkout"),
    path("counter-orders/", views.counter_orders_view, name="counter_orders"),
    path("counter-orders/state/", views.counter_orders_state_view, name="counter_orders_state"),
    path("counter-orders/<int:pk>/call/", views.counter_order_call_view, name="counter_order_call"),
    path("queue/", views.queue_dashboard_view, name="queue_dashboard"),
    path("counter-orders/<int:pk>/cancel/", views.counter_order_cancel_view, name="counter_order_cancel"),
    path("", views.sale_list_view, name="sale_list"),
    path("<int:pk>/receipt/", views.receipt_view, name="receipt"),
    path("<int:pk>/return/", return_views.return_create_view, name="return_create"),
    path("<int:pk>/void/", return_views.sale_void_view, name="sale_void"),
    path("returns/", return_views.return_list_view, name="return_list"),
    path("returns/<int:pk>/", return_views.return_detail_view, name="return_detail"),
    path("customers/", views.customer_list_view, name="customer_list"),
    path("customers/register/", views.customer_create_view, name="customer_create"),
    path("customers/<int:pk>/", views.customer_edit_view, name="customer_edit"),
    path("customers/logs/", views.customer_logs_view, name="customer_logs"),
    path("customers/<int:pk>/logs/", views.customer_log_view, name="customer_log"),
]
