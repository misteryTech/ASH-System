from django.urls import path

from . import catalog, views

app_name = "inventory"

urlpatterns = [
    path("", views.product_list, name="index"),
    path("catalog/", catalog.catalog_view, name="catalog"),
    # Products
    path("products/", views.product_list, name="product_list"),
    path("products/create/", views.product_create, name="product_create"),
    path("products/check-name/", views.product_name_check, name="product_name_check"),
    path("products/trash/", views.product_trash, name="product_trash"),
    path("products/trash/restore/", views.product_restore, name="product_restore"),
    path("products/trash/delete/", views.product_purge, name="product_purge"),
    path("products/<int:pk>/delete/", views.product_delete, name="product_delete"),
    path("products/<int:pk>/", views.product_detail, name="product_detail"),
    path("products/<int:pk>/edit/", views.product_edit, name="product_edit"),
    path("products/<int:pk>/edit-main/", views.main_product_edit, name="main_product_edit"),
    path("products/<int:pk>/add-stock/", views.product_add_stock, name="product_add_stock"),
    path("products/<int:pk>/picture/", views.product_change_picture, name="product_change_picture"),
    path("products/<int:pk>/images/upload/", views.product_image_upload, name="product_image_upload"),
    path("products/<int:pk>/images/<int:image_id>/delete/", views.product_image_delete, name="product_image_delete"),
    path(
        "products/<int:pk>/images/<int:image_id>/set-primary/",
        views.product_image_set_primary,
        name="product_image_set_primary",
    ),
    # Barcodes
    path("products/<int:pk>/barcode/", views.product_barcode_image, name="product_barcode_image"),
    path("products/<int:pk>/barcode/print/", views.product_barcode_print, name="product_barcode_print"),
    path("barcodes/print/", views.barcode_bulk_select, name="barcode_bulk_select"),
    path("barcodes/print/run/", views.barcode_bulk_print, name="barcode_bulk_print"),
    # Activity log
    path("activity-logs/", views.activity_log_list, name="activity_log_list"),
    path("stock/low/", views.low_stock_list, name="low_stock_list"),
    path("stock/incoming/", views.stock_incoming_list, name="stock_incoming_list"),
    path("stock/batches/<int:pk>/", views.stock_batch_detail, name="stock_batch_detail"),
    path("stock/batches/<int:pk>/labels/", views.stock_batch_labels_print, name="stock_batch_labels_print"),
    path("stock/batches/<int:pk>/labels/reprint/", views.stock_batch_labels_reprint, name="stock_batch_labels_reprint"),
    path("stock/batches/<int:pk>/barcode/", views.stock_batch_barcode_image, name="stock_batch_barcode_image"),
    path("stock/cost-monitor/", views.cost_monitor, name="cost_monitor"),
    # "+ New" windows (category, brand, manufacturer, supplier)
    path("lookups/<str:kind>/quick-add/", views.lookup_quick_add, name="lookup_quick_add"),
    # Categories
    path("categories/", views.category_list, name="category_list"),
    path("categories/<int:pk>/edit/", views.category_edit, name="category_edit"),
    path("categories/<int:pk>/toggle-status/", views.category_toggle, name="category_toggle"),
    # Storage locations
    path("locations/stock/", views.locations_overview, name="locations_overview"),
    path("locations/", views.location_list, name="location_list"),
    path("locations/quick-add/", views.location_quick_add, name="location_quick_add"),
    path("locations/<int:pk>/edit/", views.location_edit, name="location_edit"),
    path("locations/<int:pk>/toggle-status/", views.location_toggle, name="location_toggle"),
    # Brands
    path("brands/", views.brand_list, name="brand_list"),
    path("brands/<int:pk>/edit/", views.brand_edit, name="brand_edit"),
    path("brands/<int:pk>/toggle-status/", views.brand_toggle, name="brand_toggle"),
    # Manufacturers
    path("manufacturers/", views.manufacturer_list, name="manufacturer_list"),
    path("manufacturers/<int:pk>/edit/", views.manufacturer_edit, name="manufacturer_edit"),
    path("manufacturers/<int:pk>/toggle-status/", views.manufacturer_toggle, name="manufacturer_toggle"),
    # Suppliers
    path("suppliers/", views.supplier_list, name="supplier_list"),
    path("suppliers/<int:pk>/edit/", views.supplier_edit, name="supplier_edit"),
    path("suppliers/<int:pk>/toggle-status/", views.supplier_toggle, name="supplier_toggle"),
]
