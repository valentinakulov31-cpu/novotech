import hashlib
import json
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone

from shop.catalog_payload_builders import build_group_with_products_payload
from shop.models import Brand, Group, Product, ProductMedia
from shop.seo import build_product_seo
from shop.seo_specs import product_facts
from shop.services.catalog_ranking import increment_views
from shop.sitemaps import GroupPagesSitemap, ProducerPagesSitemap, ProductPagesSitemap


class IndexingTests(TestCase):
    def setUp(self):
        self.brand = Brand.objects.create(name="B", slug="brand")
        self.group = Group.objects.create(name="Плиты", slug="plates")
        self.product = Product.objects.create(
            name="Модель 75", brand=self.brand, group=self.group, sku="75", price=0, currency="RUB",
            description="Source", slug="plate",
            characteristics_html="<table><tr><td>Материал</td><td>www.spam.com</td></tr>"
            "<tr><td>Номинальная плотность, кг/м³</td><td><p>60</p></td><td>ГОСТ</td></tr></table>",
        )

    def test_description_uses_facts_not_model_numbers_or_contacts(self):
        description = build_product_seo(self.product)["description"]
        self.assertIn("60 кг/м³", description)
        self.assertNotIn("spam", description)
        self.product.seo_description = "Наше описание {name}"
        self.assertEqual(build_product_seo(self.product)["description"], "Наше описание Модель 75")

    def test_missing_values_and_footnotes_are_not_advertised(self):
        markup = ("<table><tr><td>Толщина</td><td>—</td></tr>"
                  "<tr><td>Номинальная плотность, кг/м³</td><td>95/110*</td></tr></table>")
        self.assertEqual(product_facts(markup, ""), ())

    def test_robots_follow_visibility_including_children(self):
        parent = Group.objects.create(name="Parent", slug="parent")
        self.assertEqual(build_group_with_products_payload(parent)["category"]["seo"]["robots"], "noindex,follow")
        self.group.parent = parent
        self.group.save()
        self.assertEqual(build_group_with_products_payload(parent)["category"]["seo"]["robots"], "index,follow")

    def test_sitemap_dates_change_on_media_but_not_views(self):
        past = timezone.now() - timedelta(days=2)
        for model in (Product, Group, Brand):
            model.objects.update(content_updated_at=past)
        increment_views("products", self.product.pk)
        self.assertEqual(ProductPagesSitemap().get_latest_lastmod(), past)
        ProductMedia.objects.create(product=self.product, url="/image", storage_path="image",
                                    mime_type="image/jpeg", size_bytes=1)
        for sitemap in (ProductPagesSitemap(), GroupPagesSitemap(), ProducerPagesSitemap()):
            self.assertGreater(sitemap.get_latest_lastmod(), past)
        self.assertContains(self.client.get("/sitemap-products.xml"), "<lastmod>")

    def test_editorial_update_is_guarded_atomic_and_idempotent(self):
        self.product.seo_title = "Manual"
        self.product.save()
        row = dict(slug="plate", source=hashlib.sha256(b"Source").hexdigest(), lead="Detail.", heading="Plate")
        def run(rows, apply):
            with patch("pathlib.Path.read_text", return_value=json.dumps(rows)):
                call_command("apply_catalog_leads", apply=apply, stdout=StringIO())
        run([row], False)
        self.product.refresh_from_db()
        self.assertEqual(self.product.description, "Source")
        with self.assertRaises(CommandError):
            run([row, dict(row, slug="missing")], True)
        with self.assertRaises(CommandError):
            run([dict(row, source="changed")], True)
        self.product.refresh_from_db()
        self.assertEqual(self.product.description, "Source")
        run([row], True)
        run([row], True)
        self.product.refresh_from_db()
        self.assertEqual(self.product.description, "Detail.\n\nSource")
        self.assertEqual(self.product.seo_title, "Manual")
        self.assertEqual(self.product.seo_h1, "Plate")
