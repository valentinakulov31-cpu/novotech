import json
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError

from django.db import transaction
from django.test import TestCase
from django.utils import timezone

from shop.models import Brand, IndexNowPage, Product, ProductCertificate, SharedProductGallery, SharedProductGalleryItem
from shop.services.catalog_import import import_products_from_workbook, workbook_bytes_from_headers_and_rows
from shop.services.catalog_visibility import set_catalog_visibility
from shop.services.indexnow import COOLDOWN, deliver_changes, initialize, read_key, submit
from shop.services.indexnow_catalog import ProductSnapshot


class IndexNowTests(TestCase):
    def setUp(self):
        self.sender = self.enterContext(patch("shop.services.indexnow.submit", return_value=200))
        self.product = Product.objects.create(name="Pipe", sku="p", price=10, currency="RUB")
        self.assertEqual(initialize(), 1)

    def test_baseline_and_no_op_saves_are_silent(self):
        with self.assertRaises(ValueError):
            initialize()
        self.product.save()
        self.assertEqual(deliver_changes("key"), (0, None))
        self.sender.assert_not_called()

    def test_snapshot_refreshes_changed_pages_and_periodically_reconciles_bulk_writes(self):
        snapshot = ProductSnapshot()
        original = snapshot.read()
        with self.assertNumQueries(1):
            self.assertEqual(snapshot.read(), original)
        self.product.description = "Edited"
        self.product.save(update_fields=["description"])
        edited = snapshot.read()
        self.assertNotEqual(edited, original)
        Product.objects.filter(pk=self.product.pk).update(price=99)
        snapshot.refresh_at = 0
        self.assertNotEqual(snapshot.read(), edited)
        self.product.is_hidden = True
        self.product.save(update_fields=["is_hidden"])
        self.assertEqual(snapshot.read(), {})

    def test_create_edit_rollback_and_cooldown(self):
        with transaction.atomic():
            Product.objects.create(name="Cancelled", sku="c", price=1, currency="RUB")
            transaction.set_rollback(True)
        Product.objects.create(name="Insulation", sku="i", price=8, currency="RUB")
        self.product.price = 11
        self.product.save(update_fields=["price"])
        self.product.description = "New"
        self.product.save()
        self.assertEqual(deliver_changes("key"), (2, 200))
        self.assertCountEqual(self.sender.call_args.args[0], ["/product/pipe", "/product/insulation"])
        self.product.description = "Latest"
        self.product.save()
        self.assertEqual(deliver_changes("key"), (0, None))
        with patch("shop.services.indexnow.timezone.now", return_value=timezone.now() + COOLDOWN):
            self.assertEqual(deliver_changes("key"), (1, 200))
        self.sender.assert_called_with(["/product/pipe"], "key")

    def test_excel_batch_and_identical_repeat(self):
        data = workbook_bytes_from_headers_and_rows(
            ["sku", "name", "price", "currency"], [["p", "Pipe", 20, "RUB"], ["other", "Other", 15, "RUB"]]
        )
        counters, issues = import_products_from_workbook(BytesIO(data))
        self.assertEqual(issues, [])
        self.assertEqual(counters["products_created"], 1)
        self.assertEqual(deliver_changes("key"), (2, 200))
        import_products_from_workbook(BytesIO(data))
        with patch("shop.services.indexnow.timezone.now", return_value=timezone.now() + COOLDOWN):
            self.assertEqual(deliver_changes("key"), (0, None))
        self.sender.assert_called_once()

    def test_noindex_hidden_brand_and_canonical(self):
        hidden = Brand.objects.create(name="Hidden", slug="hidden", is_hidden=True)
        for i, fields in enumerate([{"brand": hidden}, {"seo_robots": "NOINDEX,follow"},
                                    {"seo_canonical_url": "/product/pipe"}, {"is_hidden": True}]):
            Product.objects.create(name=f"Sample{i}", sku=f"s{i}", price=1, currency="RUB", **fields)
        set_catalog_visibility(Product.objects.filter(pk=self.product.pk), hidden=True)
        self.assertEqual(deliver_changes("key"), (0, None))
        set_catalog_visibility(Product.objects.filter(pk=self.product.pk), hidden=False)
        self.assertEqual(deliver_changes("key"), (1, 200))
        self.sender.assert_called_once_with(["/product/pipe"], "key")

    def test_certificate_and_shared_images_are_public_changes(self):
        gallery = SharedProductGallery.objects.create(name="G", slug="g")
        Product.objects.filter(pk=self.product.pk).update(shared_gallery=gallery)
        self.assertEqual(deliver_changes("key"), (0, None))
        SharedProductGalleryItem.objects.create(gallery=gallery, url="/photo", size_bytes=1)
        self.assertEqual(deliver_changes("key"), (1, 200))
        ProductCertificate.objects.create(product=self.product, title="Cert", url="/cert", size_bytes=1)
        with patch("shop.services.indexnow.timezone.now", return_value=timezone.now() + COOLDOWN):
            self.assertEqual(deliver_changes("key"), (1, 200))

    def test_pending_key_and_rate_limit_back_off_without_losing_changes(self):
        self.sender.side_effect = [202, 429, 200]
        self.product.slug = "new-slug"
        self.product.save()
        now = timezone.now()
        for minute, expected in [(0, 202), (1, None), (10, 429), (20, None), (30, 200), (45, None)]:
            with patch("shop.services.indexnow.timezone.now", return_value=now + timedelta(minutes=minute)):
                self.assertEqual(deliver_changes("key")[1], expected)
        self.sender.assert_called_with(["/product/new-slug"], "key")
        self.assertEqual(IndexNowPage.objects.get().failures, 0)

    def test_update_during_http_request_is_not_lost(self):
        def edit(*args):
            Product.objects.filter(pk=self.product.pk).update(price=45)
            return 200
        self.sender.side_effect = edit
        Product.objects.filter(pk=self.product.pk).update(price=40)
        self.assertEqual(deliver_changes("key"), (1, 200))
        with patch("shop.services.indexnow.timezone.now", return_value=timezone.now() + COOLDOWN):
            self.assertEqual(deliver_changes("key"), (1, 200))


class IndexNowTransportTests(TestCase):
    @patch("shop.services.indexnow.urlopen")
    def test_post_and_transport_errors(self, request):
        request.return_value.__enter__.return_value.status = 200
        self.assertEqual(submit(["/product/pipe"], "proof"), 200)
        post = request.call_args.args[0]
        self.assertEqual(post.full_url, "https://yandex.com/indexnow")
        self.assertEqual(json.loads(post.data), {
            "host": "nvt24.ru", "key": "proof", "urlList": ["https://nvt24.ru/product/pipe"]
        })
        request.side_effect = HTTPError(post.full_url, 429, "", {}, None)
        self.assertEqual(submit(["/product/pipe"], "proof"), 429)
        request.side_effect = TimeoutError()
        self.assertEqual(submit(["/product/pipe"], "proof"), 0)

    def test_key_must_match_file_name(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            key = "a" * 32
            proof = root / (key + ".txt")
            proof.write_text("invalid")
            with self.assertRaises(ValueError):
                read_key(root)
            proof.write_text(key)
            self.assertEqual(read_key(root), key)
