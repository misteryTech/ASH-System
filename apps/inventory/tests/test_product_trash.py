import shutil
import tempfile
from io import StringIO
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User
from apps.inventory.models import InventoryActivityLog, Product, ProductImage, ProductVariationGroup, VariationGroupImage
from apps.inventory.trash import move_to_trash, restore

from apps.sales.tests import stocked_product

from .helpers import make_product, make_user

TRASH = reverse("inventory:product_trash")
RESTORE = reverse("inventory:product_restore")
PURGE = reverse("inventory:product_purge")


def delete_url(product):
    return reverse("inventory:product_delete", args=[product.pk])


class ProductTrashTests(TestCase):
    def setUp(self):
        self.admin = make_user(User.Roles.ADMIN)
        self.client.force_login(self.admin)

    def variations(self, *names):
        group = ProductVariationGroup.objects.create(name="Spark Plug")
        return group, [
            make_product(name=f"Spark Plug - {n}", variation_name=n, variation_group=group, quantity_on_hand=2) for n in names
        ]

    def test_delete_and_restore(self):
        product = make_product(name="Oil Filter", quantity_on_hand=5)
        self.assertEqual(self.client.get(delete_url(product)).status_code, 302)  # only POST deletes
        self.assertTrue(Product.objects.filter(pk=product.pk).exists())
        self.assertContains(self.client.get(reverse("inventory:product_list")), delete_url(product))
        self.client.post(delete_url(product))
        self.assertFalse(Product.objects.exists())
        for url in (reverse("inventory:product_list"), reverse("inventory:catalog"), reverse("sales:pos"), "/"):
            self.assertNotContains(self.client.get(url), product.sku)
            self.assertNotContains(self.client.get(url), '"name": "Oil Filter"')
        self.assertRedirects(self.client.get(reverse("inventory:product_detail", args=[product.pk])), TRASH)
        self.assertEqual(self.client.get(reverse("inventory:product_edit", args=[product.pk])).status_code, 404)
        self.assertContains(self.client.get(TRASH), product.sku)
        self.assertContains(self.client.get(TRASH, {"q": "nothing"}), "matches your search")
        self.client.post(RESTORE, {"only": product.pk})
        product.refresh_from_db()
        self.assertEqual((product.deleted_at, product.is_active, product.quantity_on_hand), (None, True, 5))
        self.assertEqual(
            list(InventoryActivityLog.objects.order_by("pk").values_list("action", flat=True)),
            ["PRODUCT_DELETED", "PRODUCT_RESTORED"],
        )

    def test_inactive_product_stays_inactive_after_restore(self):
        product = make_product(is_active=False)
        move_to_trash([product], self.admin)
        self.assertFalse(restore(product, self.admin).is_active)

    def test_variations(self):
        group, (red, blue) = self.variations("Red", "Blue")
        self.client.post(delete_url(red))
        self.assertEqual(list(group.live_products), [blue])
        page = self.client.get(reverse("inventory:product_detail", args=[blue.pk]))
        self.assertEqual(page.context["variations"], [blue])
        row, = self.client.get(reverse("inventory:product_list")).context["rows"]
        self.assertEqual((row["variations"], row["stock"]), ([blue], 2))
        self.client.post(delete_url(blue), {"whole": "1"})
        self.assertFalse(group.live_products.exists())
        self.client.post(RESTORE, {"ids": [red.pk, blue.pk]})
        self.assertEqual(group.live_products.count(), 2)
        self.client.post(delete_url(blue), {"whole": "1"})
        self.assertFalse(group.live_products.exists())

    def test_not_restored_when_registered_again(self):
        group, (red, blue) = self.variations("Red", "Blue")
        single = make_product(name="Oil Filter")
        move_to_trash([red, single], self.admin)
        make_product(name="Spark Plug - Red", variation_name="red", variation_group=group)
        make_product(name="Oil Filter")
        page = self.client.post(RESTORE, {"ids": [red.pk, single.pk]}, follow=True)
        self.assertContains(page, "registered again", count=2)
        self.assertEqual(Product.all_objects.filter(deleted_at__isnull=False).count(), 2)

    def test_codes_in_the_trash_stay_reserved(self):
        product = make_product(name="Oil Filter", sku="OLD-1")
        move_to_trash([product], self.admin)
        data = {
            "name": "Other", "category": product.category_id, "unit_of_measurement": "PCS", "reorder_level": 0, "cost_price": 1,
            "selling_price": 2, "sku": "old-1", "is_active": "on",
            "spec-TOTAL_FORMS": 0, "spec-INITIAL_FORMS": 0,
        }
        page = self.client.post(reverse("inventory:product_create"), data)
        self.assertContains(page, "in the Trash uses this")
        # The same name can be registered again; a generated SKU skips the reserved ones.
        self.client.post(reverse("inventory:product_create"), {**data, "name": "Oil Filter", "sku": ""})
        self.assertEqual(Product.objects.get().name, "Oil Filter")

    def test_delete_permanently(self):
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        with override_settings(MEDIA_ROOT=media):
            group, (red, blue) = self.variations("Red", "Blue")
            photo = ProductImage.objects.create(product=red, image=ContentFile(b"x", name="red.png"))
            shared = ProductImage.objects.create(product=blue, image=photo.image.name)
            main = VariationGroupImage.objects.create(group=group, image=ContentFile(b"x", name="main.png"))
            paths = [Path(photo.image.path), Path(main.image.path)]
            self.client.post(PURGE, {"only": red.pk})  # not in the Trash
            self.assertTrue(Product.objects.filter(pk=red.pk).exists())
            move_to_trash([red, blue], self.admin)
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(PURGE, {"only": red.pk})
            self.assertEqual([p.exists() for p in paths], [True, True])  # still used
            self.assertTrue(ProductVariationGroup.objects.exists())
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(PURGE, {"ids": [blue.pk]})
            self.assertEqual([p.exists() for p in paths], [False, False])
        self.assertFalse(Product.all_objects.exists() or ProductVariationGroup.objects.exists())
        self.assertFalse(ProductImage.objects.filter(pk=shared.pk).exists())
        log = InventoryActivityLog.objects.filter(action="PRODUCT_PURGED").first()
        self.assertEqual((log.product, bool(log.product_name_snapshot)), (None, True))

    def test_products_with_records_are_kept(self):
        product = stocked_product(qty=3, name="Oil Filter")
        unused = make_product(name="Mistake")
        move_to_trash([product, unused], self.admin)
        self.assertContains(self.client.get(TRASH), "Has records", count=1)
        page = self.client.post(PURGE, {"ids": [product.pk, unused.pk]}, follow=True)
        self.assertContains(page, "it has sales, orders or stock records")
        self.assertEqual(list(Product.all_objects.all()), [product])
        self.assertFalse(InventoryActivityLog.objects.filter(action="PRODUCT_PURGED", product=product).exists())

    def test_backup_includes_the_trash(self):
        product = make_product()
        move_to_trash([product], self.admin)
        out = StringIO()
        call_command("dumpdata", "inventory.product", stdout=out)
        self.assertIn(product.sku, out.getvalue())

    def test_who_may_do_what(self):
        kept, trashed = make_product(), make_product()
        move_to_trash([trashed], self.admin)
        # role: opens the Trash and restores, deletes, deletes permanently
        for role, opens, deletes, purges in (
            (User.Roles.INVENTORY, 200, True, 403), (User.Roles.OWNER, 200, False, 302),
            (User.Roles.ACCOUNTING, 403, False, 403), (User.Roles.CASHIER, 403, False, 403),
        ):
            self.client.force_login(make_user(role))
            self.assertEqual(self.client.get(TRASH).status_code, opens, role)
            self.assertEqual(self.client.post(RESTORE).status_code, 302 if opens == 200 else 403, role)
            self.assertEqual(self.client.post(PURGE).status_code, purges, role)
            self.assertEqual(self.client.post(delete_url(kept)).status_code, 302 if deletes else 403, role)
            restore(kept, self.admin)
