import io
import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.accounts.models import User
from apps.inventory.models import Brand
from apps.inventory.tests.helpers import make_product, make_user

from .models import ShopBanner, ShopBrand, StoreSettings

MEDIA = tempfile.mkdtemp()


def png(name="banner.png"):
    buf = io.BytesIO()
    Image.new("RGB", (32, 10), "blue").save(buf, "PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


@override_settings(MEDIA_ROOT=MEDIA)
class ShopPageAdminTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.admin = make_user(User.Roles.ADMIN)
        self.brand = Brand.objects.create(name="Bosch", normalized_name="bosch")
        self.client.force_login(self.admin)

    def test_only_admin(self):
        for role in (User.Roles.OWNER, User.Roles.CASHIER):
            self.client.force_login(make_user(role))
            self.assertEqual(self.client.get(reverse("store:shop_page")).status_code, 403)

    def test_banner_add_edit_delete(self):
        resp = self.client.post(reverse("store:banner_add"), {
            "image": png(), "title": "Rainy season sale", "subtitle": "Wipers 20% off",
            "button_text": "Shop Bosch", "brand": self.brand.pk, "sort_order": 1, "is_active": "on",
        })
        self.assertRedirects(resp, reverse("store:shop_page"))
        banner = ShopBanner.objects.get()
        # A button needs somewhere to go.
        self.client.post(reverse("store:banner_edit", args=[banner.pk]), {"title": "x", "button_text": "Go", "sort_order": 0})
        banner.refresh_from_db()
        self.assertEqual(banner.title, "Rainy season sale")
        self.client.post(reverse("store:banner_edit", args=[banner.pk]), {"title": "Summer sale", "sort_order": 0, "is_active": "on"})
        banner.refresh_from_db()
        self.assertEqual(banner.title, "Summer sale")  # the picture is kept
        self.assertTrue(banner.image)
        self.client.post(reverse("store:banner_delete", args=[banner.pk]))
        self.assertFalse(ShopBanner.objects.exists())

    def test_brands_and_page_size(self):
        self.client.post(reverse("store:shop_page"), {"action": "add_brand", "brand": self.brand.pk, "logo": png("logo.png"), "sort_order": 0})
        shown = ShopBrand.objects.get()
        self.client.post(reverse("store:shop_page"), {"action": "add_brand", "brand": self.brand.pk, "sort_order": 0})
        self.assertEqual(ShopBrand.objects.count(), 1)  # a brand shows once
        self.client.post(reverse("store:shop_page"), {"action": "size", "shop_page_size": "12"})
        self.assertEqual(StoreSettings.load().shop_page_size, 12)
        self.client.post(reverse("store:shop_page"), {"action": "size", "shop_page_size": "2"})
        self.assertEqual(StoreSettings.load().shop_page_size, 12)  # 8 to 96
        self.client.post(reverse("store:shop_brand_remove", args=[shown.pk]))
        self.assertFalse(ShopBrand.objects.exists())

    def test_front_page_shows_banners_brands_and_page_size(self):
        ShopBanner.objects.create(image=png(), title="Big sale", button_text="Shop Bosch", brand=self.brand)
        ShopBanner.objects.create(image=png(), title="Hidden one", is_active=False)
        ShopBrand.objects.create(brand=self.brand)
        make_product(name="Bosch Wiper", selling_price=10, brand=self.brand)
        StoreSettings.objects.update_or_create(pk=1, defaults={"shop_page_size": 16})
        self.client.logout()
        resp = self.client.get("/")
        self.assertContains(resp, "Big sale")
        self.assertNotContains(resp, "Hidden one")
        self.assertContains(resp, 'id="shopBanners"')
        self.assertContains(resp, "Shop by brand")
        self.assertContains(resp, f'data-brand="{self.brand.pk}"', count=2)  # banner button + brand tile
        self.assertEqual(resp.context["shop_settings"], {"pageSize": 16, "showPrices": True})
        self.assertEqual(resp.context["products_data"][0]["brandId"], self.brand.pk)

    def test_prices_can_be_hidden(self):
        from apps.sales.models import CounterOrder

        product = make_product(name="Bosch Wiper", selling_price=777, quantity_on_hand=5)
        self.client.post(reverse("store:shop_page"), {"action": "prices"})  # switched off
        self.assertFalse(StoreSettings.load().shop_show_prices)
        self.client.logout()
        resp = self.client.get("/")
        self.assertNotIn("price", resp.context["products_data"][0])
        self.assertNotContains(resp, "777")
        resp = self.client.post(reverse("shop:place_order"), {"cart": f'[{{"id": {product.pk}, "qty": 1}}]'}, follow=True)
        order = CounterOrder.objects.get()
        self.assertEqual(order.total, 777)  # the cashier still gets the price
        self.assertContains(resp, "Bosch Wiper")
        self.assertNotContains(resp, "777.00")
        self.assertNotContains(self.client.get("/"), "777.00")  # the "waiting" notice

        self.client.force_login(self.admin)
        self.client.post(reverse("store:shop_page"), {"action": "prices", "shop_show_prices": "on"})
        self.assertContains(self.client.get("/"), "777.00")
        self.assertContains(self.client.get(reverse("shop:order", args=[order.token])), "777.00")

    def test_all_pictures_are_sent_main_one_first(self):
        from apps.inventory.models import ProductImage

        product = make_product(name="Bosch Wiper")
        ProductImage.objects.create(product=product, image=png("side.png"), sort_order=0)
        main = ProductImage.objects.create(product=product, image=png("main.png"), sort_order=1, is_primary=True)
        card = self.client.get("/").context["products_data"][0]
        self.assertEqual(len(card["images"]), 2)
        self.assertEqual(card["images"][0], main.image.url)
        self.assertEqual(card["image"], main.image.url)

    def test_variations_come_with_their_main_product(self):
        from apps.inventory.models import ProductImage, ProductVariationGroup, VariationGroupImage

        group = ProductVariationGroup.objects.create(name="Spark Plug")
        red, blue = (
            make_product(name=f"Spark Plug - {name}", variation_name=name, variation_group=group, quantity_on_hand=5,
                         description="Iridium tip", country_of_origin="Japan", sku=f"SECRET-{name}", cost_price="12.34")
            for name in ("Red", "Blue")
        )
        photo = ProductImage.objects.create(product=red, image=png("red.png"), is_primary=True)
        main = VariationGroupImage.objects.create(group=group, image=png("main.png"), is_primary=True)
        single = make_product(name="Bosch Wiper")
        self.client.logout()
        resp = self.client.get("/")
        cards = {c["id"]: c for c in resp.context["products_data"]}
        self.assertEqual(resp.context["main_products"], {group.pk: {"name": "Spark Plug", "images": [main.image.url]}})
        self.assertEqual((cards[red.pk]["group"], cards[red.pk]["label"], cards[single.pk]["group"]), (group.pk, "Red", None))
        self.assertEqual(cards[red.pk]["images"], [photo.image.url, main.image.url])
        self.assertEqual(cards[blue.pk]["about"], "Iridium tip")
        self.assertIn(["Country of origin", "Japan"], cards[blue.pk]["details"])
        for private in ("SECRET-", "12.34"):
            self.assertNotContains(resp, private)

    def test_front_page_without_banners_shows_welcome(self):
        self.client.logout()
        resp = self.client.get("/")
        self.assertNotContains(resp, 'id="shopBanners"')
        self.assertNotContains(resp, "Shop by brand")
        self.assertContains(resp, "Welcome to")


@override_settings(MEDIA_ROOT=MEDIA)
class ShopPaymentOptionTests(TestCase):
    def test_defaults_seeded(self):
        from .models import ShopPaymentOption

        self.assertEqual(list(ShopPaymentOption.objects.values_list("name", flat=True)), ["Cash", "GCash / Maya", "Card"])

    def test_admin_manages_and_front_shows_below_send_button(self):
        from .models import ShopPaymentOption

        self.client.force_login(make_user(User.Roles.ADMIN))
        self.client.post(reverse("store:payment_add"), {
            "name": "Maya QR", "logo": png("maya.png"), "details": "Scan the QR at the counter", "sort_order": 5, "is_active": "on",
        })
        maya = ShopPaymentOption.objects.get(name="Maya QR")
        card = ShopPaymentOption.objects.get(name="Card")
        self.client.post(reverse("store:payment_edit", args=[card.pk]), {"name": "Card", "sort_order": 2})  # hide it
        cash = ShopPaymentOption.objects.get(name="Cash")
        self.client.post(reverse("store:payment_delete", args=[cash.pk]))
        self.assertContains(self.client.get(reverse("store:shop_page")), "Maya QR")
        self.client.force_login(make_user(User.Roles.CASHIER))
        self.assertEqual(self.client.post(reverse("store:payment_delete", args=[maya.pk])).status_code, 403)

        self.client.logout()
        page = self.client.get("/").content.decode()
        self.assertIn("Payments accepted at the counter", page)
        self.assertIn("Scan the QR at the counter", page)
        self.assertIn("GCash / Maya", page)
        self.assertNotIn('title="Card"', page)
        self.assertNotIn('title="Cash"', page)
        self.assertLess(page.index('id="shop-submit"'), page.index("Payments accepted at the counter"))


@override_settings(MEDIA_ROOT=MEDIA)
class QueueVideoTests(TestCase):
    def setUp(self):
        self.client.force_login(make_user(User.Roles.ADMIN))

    def mp4(self, name="promo.mp4"):
        return SimpleUploadedFile(name, b"\x00\x00\x00\x18ftypmp42" + b"0" * 100, content_type="video/mp4")

    def test_youtube_id(self):
        from .video import youtube_id

        for url in ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "https://youtu.be/dQw4w9WgXcQ?t=3",
                    "https://www.youtube.com/shorts/dQw4w9WgXcQ", "https://youtube.com/watch?feature=x&v=dQw4w9WgXcQ"):
            self.assertEqual(youtube_id(url), "dQw4w9WgXcQ", url)
        self.assertEqual(youtube_id("https://vimeo.com/123"), "")

    def test_admin_adds_file_and_youtube_videos(self):
        from .models import QueueVideo

        self.client.post(reverse("store:video_add"), {"title": "Promo", "video": self.mp4(), "sort_order": 1, "is_active": "on"})
        self.client.post(reverse("store:video_add"), {"title": "Tips", "youtube_url": "https://youtu.be/dQw4w9WgXcQ", "sort_order": 2, "is_active": "on"})
        self.client.post(reverse("store:video_add"), {"title": "Nothing", "sort_order": 3})
        self.client.post(reverse("store:video_add"), {"title": "Bad", "video": SimpleUploadedFile("x.exe", b"MZ"), "sort_order": 3})
        self.client.post(reverse("store:video_add"), {"title": "Vimeo", "youtube_url": "https://vimeo.com/1", "sort_order": 3})
        self.assertEqual(list(QueueVideo.objects.values_list("title", flat=True)), ["Promo", "Tips"])
        page = self.client.get(reverse("store:shop_page"))
        self.assertContains(page, "Waiting-area videos")
        self.assertContains(page, "Promo")

        # Swap the file for a YouTube link: the old file is removed.
        promo = QueueVideo.objects.get(title="Promo")
        path = promo.video.path
        self.client.post(reverse("store:video_edit", args=[promo.pk]), {"title": "Promo", "youtube_url": "https://youtu.be/aaaaaaaaaaa", "sort_order": 1, "is_active": "on"})
        promo.refresh_from_db()
        self.assertFalse(promo.video)
        self.assertEqual(promo.youtube_id, "aaaaaaaaaaa")
        import os
        self.assertFalse(os.path.exists(path))

        self.client.force_login(make_user(User.Roles.CASHIER))
        self.assertEqual(self.client.get(reverse("store:video_add")).status_code, 403)

    def test_display_plays_videos_and_follows_changes(self):
        from .models import QueueVideo

        self.client.logout()
        board = self.client.get(reverse("shop:queue_display"))
        self.assertNotContains(board, 'id="qd-video"')  # no videos: numbers only
        before = self.client.get(reverse("shop:queue_state")).json()
        self.assertEqual(before["videos"], [])

        QueueVideo.objects.create(title="Promo", video=self.mp4())
        QueueVideo.objects.create(title="Tips", youtube_url="https://youtu.be/dQw4w9WgXcQ")
        QueueVideo.objects.create(title="Off", youtube_url="https://youtu.be/bbbbbbbbbbb", is_active=False)
        board = self.client.get(reverse("shop:queue_display"))
        self.assertContains(board, 'id="qd-video"')
        self.assertContains(board, "has-video")
        config = board.context["display_config"]
        self.assertEqual([v["type"] for v in config["videos"]], ["file", "youtube"])
        self.assertFalse(config["videoSound"])
        after = self.client.get(reverse("shop:queue_state")).json()
        self.assertNotEqual(after["videosVersion"], before["videosVersion"])
        self.assertEqual(after["videosVersion"], config["videosVersion"])
        # The video file can be played from other devices (the TV).
        self.assertTrue(config["videos"][0]["src"].startswith("/media/shop/videos/"))
