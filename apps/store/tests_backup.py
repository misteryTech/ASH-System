import json
import shutil
import tempfile
import zipfile
from pathlib import Path
from unittest import mock

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from apps.accounts.models import RolePermission, User
from apps.inventory.models import Product
from apps.inventory.tests.helpers import make_product, make_user
from apps.sales.models import Customer

from . import backup
from .models import StoreSettings


class TempFoldersMixin:
    def setUp(self):
        super().setUp()
        self.tmp = Path(tempfile.mkdtemp())
        self.media = self.tmp / "media"
        (self.media / "products").mkdir(parents=True)
        (self.media / "products" / "photo.jpg").write_bytes(b"jpeg-bytes")
        (self.media / "shop" / "videos").mkdir(parents=True)
        (self.media / "shop" / "videos" / "big.mp4").write_bytes(b"video")
        self.override = override_settings(BACKUP_DIR=self.tmp / "backups", MEDIA_ROOT=self.media)
        self.override.enable()
        cache.clear()

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.tmp, ignore_errors=True)
        super().tearDown()


class BackupPageTests(TempFoldersMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.admin = make_user(User.Roles.ADMIN)
        self.client.force_login(self.admin)
        make_product()

    def test_only_admin(self):
        path = backup.create_backup()
        for role in (User.Roles.OWNER, User.Roles.CEO, User.Roles.CASHIER, User.Roles.INVENTORY, User.Roles.ACCOUNTING):
            self.client.force_login(make_user(role))
            self.assertEqual(self.client.get(reverse("store:backup")).status_code, 403)
            self.assertEqual(self.client.get(reverse("store:backup_download", args=[path.name])).status_code, 403)
            self.assertEqual(self.client.post(reverse("store:backup_delete", args=[path.name])).status_code, 403)
        self.assertTrue(path.exists())

    def test_backup_now_contents(self):
        resp = self.client.post(reverse("store:backup"), {"action": "backup_now"})
        self.assertRedirects(resp, reverse("store:backup"))
        [row] = backup.list_backups()
        self.assertEqual(row["info"]["counts"]["products"], 1)
        self.assertEqual(row["info"]["by"], self.admin.get_full_name() or self.admin.username)
        with zipfile.ZipFile(row["path"]) as zf:
            names = zf.namelist()
            records = json.loads(zf.read("data.json"))
        self.assertIn("media/products/photo.jpg", names)
        self.assertNotIn("media/shop/videos/big.mp4", names)  # videos are left out
        models = {r["model"] for r in records}
        self.assertIn("inventory.product", models)
        self.assertIn("accounts.user", models)
        self.assertNotIn("sessions.session", models)
        page = self.client.get(reverse("store:backup"))
        self.assertContains(page, row["name"])

    def test_download_and_delete(self):
        path = backup.create_backup(user=self.admin)
        resp = self.client.get(reverse("store:backup_download", args=[path.name]))
        self.assertEqual(resp.status_code, 200)
        self.assertIn("attachment", resp["Content-Disposition"])
        self.assertTrue(b"".join(resp.streaming_content).startswith(b"PK"))
        # Close only the file: resp.close() would fire request_finished, which
        # closes the test's database connection.
        for closer in resp._resource_closers:
            closer()
        self.assertEqual(self.client.get(reverse("store:backup_download", args=["..%5Csecret.zip"])).status_code, 404)
        self.assertEqual(self.client.get(reverse("store:backup_download", args=["other.zip"])).status_code, 404)
        self.client.post(reverse("store:backup_delete", args=[path.name]))
        self.assertFalse(path.exists())

    def test_keep_and_copy(self):
        copy_dir = self.tmp / "usb"
        resp = self.client.post(reverse("store:backup"), {
            "action": "settings", "backup_keep": 2, "backup_copy_dir": str(copy_dir),
        })
        self.assertRedirects(resp, reverse("store:backup"))
        from datetime import timedelta

        from django.utils import timezone as tz

        start = tz.localtime()
        names = [backup.create_backup(now=start + timedelta(seconds=i)).name for i in range(3)]
        kept = [b["name"] for b in backup.list_backups()]
        self.assertEqual(kept, sorted(names, reverse=True)[:2])
        self.assertEqual(len(list(copy_dir.glob("*.zip"))), 3)  # copies are not pruned

    def test_bad_copy_folder(self):
        resp = self.client.post(reverse("store:backup"), {"action": "settings", "backup_keep": 5, "backup_copy_dir": "relative\\folder"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(StoreSettings.load().backup_copy_dir, "")

    def test_auto_backup_due(self):
        self.assertFalse(backup.auto_backup_due())  # off by default
        s = StoreSettings.load()
        s.backup_auto = True
        s.save()
        self.assertTrue(backup.auto_backup_due())
        backup.create_backup(automatic=True)
        self.assertFalse(backup.auto_backup_due())
        self.assertTrue(backup.list_backups()[0]["name"].endswith("-auto.zip"))

    def test_middleware_starts_auto_backup_in_background(self):
        s = StoreSettings.load()
        s.backup_auto = True
        s.save()
        with mock.patch("apps.store.backup.threading.Thread") as thread:
            self.client.get(reverse("store:backup"))
            self.client.get(reverse("store:backup"))  # checked at most every 10 minutes
        thread.assert_called_once()
        thread.return_value.start.assert_called_once()


class RestoreTests(TempFoldersMixin, TransactionTestCase):
    serialized_rollback = True

    def test_backup_and_restore_round_trip(self):
        admin = make_user(User.Roles.ADMIN)
        product = make_product()
        Customer.objects.create(name="Juan Dela Cruz", phone="0917")
        perms_before = RolePermission.objects.count()
        path = backup.create_backup(user=admin)

        # Things go wrong after the backup.
        Product.objects.all().delete()
        Customer.objects.filter(name="Juan Dela Cruz").update(name="Changed")
        Customer.objects.create(name="Made after backup")
        (self.media / "products" / "photo.jpg").unlink()

        call_command("restore_backup", str(path), "--yes", stdout=open(self.tmp / "out.txt", "w"))

        self.assertTrue(Product.objects.filter(pk=product.pk, sku=product.sku).exists())
        self.assertEqual(list(Customer.objects.values_list("name", flat=True)), ["Juan Dela Cruz"])
        self.assertEqual(RolePermission.objects.count(), perms_before)
        self.assertTrue(User.objects.get(pk=admin.pk).check_password("Test-pass-123!"))
        self.assertEqual((self.media / "products" / "photo.jpg").read_bytes(), b"jpeg-bytes")

    def test_restore_rejects_other_files(self):
        bad = self.tmp / "not-a-backup.zip"
        with zipfile.ZipFile(bad, "w") as zf:
            zf.writestr("hello.txt", "hi")
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError):
            call_command("restore_backup", str(bad), "--yes")
