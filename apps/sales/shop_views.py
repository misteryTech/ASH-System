"""The public Shop page: customers browse the items, build an order and
pay for it at the counter. No login; nothing here changes stock or money."""

import hashlib
import json

from django.contrib import messages
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.inventory.catalog import old_physical_details
from apps.inventory.models import Category, sorted_images
from apps.inventory.utils import generate_barcode_png
from apps.store import qr
from apps.store.shop_link import shop_url
from apps.store.models import QueueVideo, ShopBanner, ShopBrand, ShopPaymentOption, StoreSettings

from . import counter_orders
from .models import CounterOrder
from .services import unit_price

SESSION_KEY = "shop_orders"  # tokens of the orders placed from this browser
MAX_WAITING_PER_BROWSER = 3


def _details(product):
    """(label, value) rows customers may see: no SKU, cost, location or stock count."""
    rows = [
        ("Category", product.category.name),
        ("Brand", product.brand.name if product.brand_id else ""),
        ("Manufacturer", product.manufacturer.name if product.manufacturer_id else ""),
        ("Made by", product.made_by),
        ("Country of origin", product.country_of_origin),
        *old_physical_details(product),
    ]
    rows += [(v.attribute.name, f"{v.value} {v.attribute.unit}".strip()) for v in product.attribute_values.all()]
    return [[label, str(value)] for label, value in rows if value not in (None, "")]


def _main_products(products):
    """{group id: name and main images} for the variations shown. The page
    groups them into one card, like the Product Catalog."""
    groups = {}
    for product in products:
        group = product.variation_group
        if group and group.pk not in groups:
            groups[group.pk] = {"name": group.name, "images": [img.image.url for img in sorted_images(group)]}
    return groups


def _card(product, show_prices):
    images = product.all_pictures  # prefetched
    image = images[0] if images else None
    stock = product.quantity_on_hand
    card = {
        "id": product.pk,
        "name": product.name,
        "brand": product.brand.name if product.brand_id else "",
        "brandId": product.brand_id,
        "category": product.category_id,
        "description": product.short_description,
        "about": product.description or product.short_description,
        "details": _details(product),
        "group": product.variation_group_id,
        "label": product.variation_label if product.variation_group_id else "",
        "max": min(stock, counter_orders.MAX_QTY),  # what one order may ask for
        "status": "out" if stock <= 0 else ("low" if stock <= product.reorder_level else "in"),
        "image": image.image.url if image else "",
        "images": [img.image.url for img in images],  # all of them, for the product window
        "unit": product.get_unit_of_measurement_display(),
    }
    if show_prices:  # hidden prices are not sent to the browser at all
        price = unit_price(product)
        card["price"] = str(price)
        card["regular"] = str(product.selling_price) if price < product.selling_price else ""
    return card


def shop_view(request):
    store_settings = StoreSettings.load()
    show_prices = store_settings.shop_show_prices
    products = list(
        counter_orders.shop_products()
        .select_related("brand", "category", "manufacturer", "variation_group")
        .prefetch_related("images", "variation_group__images", "attribute_values__attribute")
        .order_by("name")
    )
    cards = [_card(p, show_prices) for p in products]
    categories = Category.objects.filter(pk__in={c["category"] for c in cards}).order_by("name")
    tokens = request.session.get(SESSION_KEY, [])
    my_orders = list(CounterOrder.objects.filter(token__in=tokens, status=CounterOrder.Status.PENDING).order_by("-pk")[:3])
    return render(request, "shop/home.html", {
        "products_data": cards,
        "main_products": _main_products(products),
        "categories": categories,
        "my_orders": my_orders,
        "banners": ShopBanner.objects.filter(is_active=True).select_related("brand"),
        "shop_brands": ShopBrand.objects.filter(brand__is_active=True).select_related("brand"),
        "payment_options": ShopPaymentOption.objects.filter(is_active=True),
        "show_prices": show_prices,
        "shop_settings": {"pageSize": store_settings.shop_page_size, "showPrices": show_prices},
    })


@require_POST
def place_order_view(request):
    if request.POST.get("website"):  # hidden field: only bots fill it in
        return redirect("shop:home")
    tokens = request.session.get(SESSION_KEY, [])
    waiting = CounterOrder.objects.filter(token__in=tokens, status=CounterOrder.Status.PENDING).count()
    if waiting >= MAX_WAITING_PER_BROWSER:
        messages.error(request, "You already have orders waiting at the counter. Please pay for them first.")
        return redirect("shop:home")
    try:
        cart = json.loads(request.POST.get("cart") or "[]")
        lines = [(item["id"], item["qty"]) for item in cart]
    except (ValueError, TypeError, KeyError):
        messages.error(request, "Your cart could not be read. Please refresh the page and try again.")
        return redirect("shop:home")
    try:
        order = counter_orders.place_order(
            lines=lines, name=request.POST.get("name", ""), phone=request.POST.get("phone", ""),
            note=request.POST.get("note", ""),
        )
    except counter_orders.OrderError as exc:
        messages.error(request, str(exc))
        return redirect("shop:home")
    request.session[SESSION_KEY] = (tokens + [order.token])[-10:]
    return redirect(reverse("shop:order", args=[order.token]) + "?new=1")


def order_state(order):
    """What the customer's pages need to stay up to date."""
    state = {"status": order.status, "label": order.get_status_display(), "serving": ""}
    if order.status == CounterOrder.Status.PENDING and order.serving_at:
        state["serving"] = order.serving_by_name or "The cashier"
    if order.status == CounterOrder.Status.PAID and order.sale_id:
        state["receipt"] = order.sale.receipt_number
        state["total"] = f"{order.sale.total:,.2f}"
    if order.status == CounterOrder.Status.CANCELLED:
        state["reason"] = order.cancel_reason
    return state


def order_status_view(request, token):
    """Polled by the order page and the Shop page's "waiting" notices."""
    counter_orders.expire_old_orders()
    order = get_object_or_404(CounterOrder.objects.select_related("sale"), token=token)
    response = JsonResponse(order_state(order))
    response["Cache-Control"] = "no-store"
    return response


def _queue_videos():
    """The waiting-area playlist set on Administration → Shop Page."""
    playlist = []
    for v in QueueVideo.objects.filter(is_active=True):
        if v.video:
            playlist.append({"type": "file", "src": v.video.url, "title": v.title})
        elif v.youtube_id:
            playlist.append({"type": "youtube", "id": v.youtube_id, "title": v.title})
    return playlist


def _videos_version(playlist):
    """Changes whenever the playlist changes, so open displays reload it."""
    return hashlib.sha1(json.dumps([playlist, StoreSettings.load().queue_video_sound]).encode()).hexdigest()[:12]


def queue_display_view(request):
    """Full-screen queue board for a TV in the store (no login), with the
    waiting-area videos beside the order numbers."""
    playlist = _queue_videos()
    return render(request, "shop/queue_display.html", {
        "display_config": {
            "stateUrl": reverse("shop:queue_state"),
            "videos": playlist,
            "videoSound": StoreSettings.load().queue_video_sound,
            "videosVersion": _videos_version(playlist),
        },
    })


def queue_state_view(request):
    board = counter_orders.queue_board()
    playlist = _queue_videos()
    board.update({"videos": playlist, "videoSound": StoreSettings.load().queue_video_sound,
                  "videosVersion": _videos_version(playlist)})
    response = JsonResponse(board)
    response["Cache-Control"] = "no-store"
    return response



def queue_qr_view(request):
    """QR code on the queue board that opens the Shop on customers' phones.
    It only ever holds the Shop address, so it is safe to serve publicly."""
    response = HttpResponse(qr.to_png(shop_url(request), scale=8), content_type="image/png")
    response["Cache-Control"] = "no-store"
    return response


def order_barcode_view(request, token):
    order = get_object_or_404(CounterOrder, token=token)
    response = HttpResponse(generate_barcode_png(order.scan_code), content_type="image/png")
    response["Cache-Control"] = "private, max-age=86400"
    return response


def order_view(request, token):
    counter_orders.expire_old_orders()
    order = get_object_or_404(CounterOrder.objects.select_related("sale").prefetch_related("items"), token=token)
    return render(request, "shop/order.html", {
        "order": order,
        "show_prices": order.status == CounterOrder.Status.PAID or StoreSettings.load().shop_show_prices,
        "just_sent": request.GET.get("new") == "1",
        "payment_options": ShopPaymentOption.objects.filter(is_active=True),
    })
