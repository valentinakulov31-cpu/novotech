from io import BytesIO
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from shop.models import ContactInfo, HtmlContent, Product, PUBLISH_STATUS_PUBLISHED
from shop.tests_catalog_support import CatalogApiFixtureBase


class RecoveryTests(CatalogApiFixtureBase):
    def test_missing_assets_are_private_and_reappear_after_restore(self):
        root = Path(self.media_root)
        (root / "b.jpg").unlink()
        (root / "certificate.pdf").unlink()
        self.product.media = ["/static/b.jpg", "/static/a.jpg"]
        self.product.save()
        path = f"/v1/products/{self.product.pk}"
        detail = self.client.get(path).json()
        self.assertEqual(detail["media"], ["/static/a.jpg"])
        self.assertEqual(detail["seo"]["og_image"], "/static/a.jpg")
        self.assertEqual(len(detail["media_list"]), 1)
        self.assertEqual(detail["certificates_list"], [])
        self.assertEqual(self.client.get(path + "/certificates").json(), [])
        self.assertEqual(len(self.client.get(path + "/media").json()), 1)
        self.assertEqual(self.product.certificates.count(), 1)
        for route in ("/v1/products", "/v1/groups/tree", f"/v1/brands/{self.brand.slug}"):
            self.assertNotContains(self.client.get(route), "/static/b.jpg")
        (root / "b.jpg").write_bytes(b"fixture")
        self.assertEqual(self.client.get(path).json()["seo"]["og_image"], "/static/b.jpg")

    def test_post_rejects_anonymous_and_staff_without_permissions(self):
        for user in (None, get_user_model().objects.create_user("reader", is_staff=True)):
            self.client.force_authenticate(user=user)
            for path in ("products", "brands", "groups", "news", f"products/{self.product.pk}/media",
                         f"products/{self.product.pk}/attributes"):
                with self.subTest(path=path):
                    self.assertEqual(self.client.post("/v1/" + path, {}).status_code, 403)

    def test_writes_use_the_same_routes_as_reads(self):
        self.client.force_authenticate(user=get_user_model().objects.create_superuser("writer"))
        self.client.get(reverse("products-list"))
        product = dict(sku="RECOVERY", name="Recovery", price=10, currency="RUB",
                       group_id=self.group.id, brand_id=self.brand.id)
        for path, data in [
            ("brands", dict(slug="test-brand", name="Test brand")),
            ("groups", dict(slug="test-group", name="Test group")),
            ("news", dict(title="Story", slug="story", content="Article")),
            ("products", product),
        ]:
            response = self.client.post("/v1/" + path, data, format="json")
            self.assertEqual(response.status_code, 200, response.content)
        item = Product.objects.get(sku="RECOVERY")
        self.assertContains(self.client.get("/v1/products"), "RECOVERY")
        self.assertEqual(self.client.post("/v1/products", dict(product, group_id=123456)).status_code, 400)
        path = f"/v1/products/{item.pk}"
        attr = dict(attribute_id=self.char_cover.pk, value_text="Test")
        self.assertEqual(self.client.post(path + "/attributes", attr).status_code, 200)
        self.assertEqual(self.client.post(path + "/media", {}).status_code, 400)
        buffer = BytesIO()
        Image.new("RGB", (4, 4)).save(buffer, "PNG")
        file = SimpleUploadedFile("test.png", buffer.getvalue(), content_type="image/png")
        self.assertEqual(self.client.post(path + "/media", {"file": file}).status_code, 200)
        self.assertEqual(len(self.client.get(path + "/media").json()), 1)

    def test_empty_news_not_in_sitemap(self):
        self.assertNotContains(self.client.get("/sitemap-static.xml"), "/news</loc>")

    def test_schedule_placeholder_uses_escaped_public_contact(self):
        HtmlContent.objects.create(html_first="Office", html_second="Hours: {schedule}", status=PUBLISH_STATUS_PUBLISHED)
        ContactInfo.objects.create(schedule="09:00 < 18:00\nFriday", status=PUBLISH_STATUS_PUBLISHED)
        result = self.client.get("/v1/html-content").json()
        self.assertEqual(result["html_second"], "Hours: <p>09:00 &lt; 18:00</p><p>Friday</p>")
