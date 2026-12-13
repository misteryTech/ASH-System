import shutil
import tempfile
from io import BytesIO

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.accounts.models import User
from apps.inventory.tests.helpers import make_user

from .models import DEFAULT_MERCHANT_NAME, StoreSettings

MEDIA_DIR = tempfile.mkdtemp()


def png_upload(name="icon.png"):
    buffer = BytesIO()
    Image.new("RGB", (32, 32), "red").save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


@override_settings(MEDIA_ROOT=MEDIA_DIR)
class StoreSettingsTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA_DIR, ignore_errors=True)

    def setUp(self):
        cache.clear()
        self.admin = make_user(User.Roles.ADMIN)
        self.url = reverse("store:settings")

    def test_only_administrators_can_open_the_page(self):
        for role in (User.Roles.OWNER, User.Roles.INVENTORY, User.Roles.CASHIER, User.Roles.ACCOUNTING):
            self.client.force_login(make_user(role))
            self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_default_name_shown_before_anything_is_saved(self):
        resp = self.client.get(reverse("accounts:login"))
        self.assertContains(resp, f"| {DEFAULT_MERCHANT_NAME}</title>", html=False)

    def test_changing_name_and_icon_updates_every_page(self):
        self.client.force_login(self.admin)
        resp = self.client.post(self.url, {"merchant_name": "  Juan's   Auto Parts ", "icon": png_upload()})
        self.assertRedirects(resp, self.url)

        settings_obj = StoreSettings.load()
        self.assertEqual(settings_obj.merchant_name, "Juan's Auto Parts")
        self.assertTrue(settings_obj.icon.name.startswith("store/"))
        self.assertEqual(settings_obj.updated_by, self.admin)

        page = self.client.get(reverse("dashboard:index"))
        self.assertContains(page, "Juan&#x27;s Auto Parts</span>")
        self.assertContains(page, f'href="{settings_obj.icon.url}" rel="icon"')

        self.client.logout()
        login = self.client.get(reverse("accounts:login"))
        self.assertContains(login, settings_obj.icon.url)
        self.assertContains(login, "| Juan&#x27;s Auto Parts</title>")

    def test_replacing_and_removing_icon_deletes_old_file(self):
        self.client.force_login(self.admin)
        self.client.post(self.url, {"merchant_name": "Shop", "icon": png_upload("first.png")})
        first = StoreSettings.load().icon
        storage, first_name = first.storage, first.name

        self.client.post(self.url, {"merchant_name": "Shop", "icon": png_upload("second.png")})
        second_name = StoreSettings.load().icon.name
        self.assertNotEqual(first_name, second_name)
        self.assertFalse(storage.exists(first_name))

        self.client.post(self.url, {"merchant_name": "Shop", "remove_icon": "on"})
        self.assertFalse(StoreSettings.load().icon)
        self.assertFalse(storage.exists(second_name))
        self.assertContains(self.client.get(self.url), "assets/img/logo.png")

    def test_saving_name_only_keeps_current_icon(self):
        self.client.force_login(self.admin)
        self.client.post(self.url, {"merchant_name": "Shop", "icon": png_upload()})
        icon_name = StoreSettings.load().icon.name
        self.client.post(self.url, {"merchant_name": "New Name"})
        settings_obj = StoreSettings.load()
        self.assertEqual((settings_obj.merchant_name, settings_obj.icon.name), ("New Name", icon_name))

    def test_rejects_blank_name_and_non_image(self):
        self.client.force_login(self.admin)
        resp = self.client.post(self.url, {"merchant_name": "   "})
        self.assertContains(resp, "This field is required.")
        bad = SimpleUploadedFile("icon.png", b"not an image", content_type="image/png")
        resp = self.client.post(self.url, {"merchant_name": "Shop", "icon": bad})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(StoreSettings.load().icon)
