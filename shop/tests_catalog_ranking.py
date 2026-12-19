from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework.test import APIClient

from shop.models import Brand, Group, GroupViews, Product, ProductViews


@override_settings(ALLOWED_HOSTS=["testserver"], CATALOG_VIEWS_REDIS_URL=None)
class CatalogRankingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.root = Group.objects.create(name="Heating", slug="heating")
        cls.pipes = Group.objects.create(name="Pipes", slug="pipes", parent=cls.root)
        cls.other = Group.objects.create(name="Other", slug="other")
        cls.direct = Product.objects.create(group=cls.root, name="Direct", sku="001", price=1)
        cls.pipe = Product.objects.create(group=cls.pipes, name="Pipe", sku="002", price=2)
        cls.boosted = Product.objects.create(group=cls.other, name="Featured", sku="003", price=3, rating=1)
        cls.hidden = Product.objects.create(
            group=cls.pipes, name="Hidden", sku="004", price=4, rating=100, is_hidden=True
        )
        brand = Brand.objects.create(name="Secret", slug="secret", is_hidden=True)
        cls.secret = Product.objects.create(
            group=cls.pipes, name="Secret", sku="005", price=5, rating=99, brand=brand
        )

    def setUp(self):
        cache.clear()
        self.api = APIClient(HTTP_USER_AGENT="Mozilla/5.0")

    def test_group_branch_and_stable_order(self):
        ProductViews.objects.create(product=self.pipe, count=7)
        GroupViews.objects.create(group=self.other, count=3)
        roots = self.api.get(reverse("groups-list"), {"roots_only": "true"}).json()
        self.assertEqual([x["slug"] for x in roots], ["other", "heating"])
        self.root.rating = 3
        self.root.save()
        self.assertEqual(self.api.get(reverse("groups-tree")).json()[0]["slug"], "heating")
        detail = self.api.get(reverse("groups-detail", args=["heating"])).json()
        self.assertEqual([c["slug"] for c in detail["children"]], ["pipes"])
        self.assertEqual([p["sku"] for p in detail["products"]], ["002", "001"])
        self.assertEqual(detail["products"][0]["group_slug"], "pipes")
        child = self.api.get(reverse("groups-detail", args=["pipes"])).json()
        self.assertEqual([p["sku"] for p in child["products"]], ["002"])
        for context in ({"group_slug": "heating"}, {"group_id": self.root.pk}):
            page = self.api.post(reverse("catalog-results"), {"context": context, "sort": "popular"}, format="json")
            self.assertEqual([p["sku"] for p in page.json()["results"]], ["002", "001"])
        popular = self.api.get(reverse("products-list"), {"popular": "true"}).json()
        self.assertEqual([p["sku"] for p in popular], ["003", "002", "001"])
        self.direct.rating = 10
        self.direct.save()
        self.assertEqual(self.api.get(reverse("products-list"), {"popular": "true"}).json()[0]["sku"], "001")

    def test_views_are_explicit_deduplicated_and_never_accept_counts(self):
        self.api.get(reverse("products-detail", args=[self.pipe.pk]))
        self.assertFalse(ProductViews.objects.exists())
        url = reverse("product-view", args=[self.pipe.pk])
        self.api.post(url, HTTP_USER_AGENT="YandexBot")
        self.assertFalse(ProductViews.objects.exists())
        for _ in range(2):
            self.assertEqual(self.api.post(url, {"count": 999}).status_code, 204)
        self.api.post(url, HTTP_X_FORWARDED_FOR="192.0.2.1")
        self.pipe.save()
        self.assertEqual(ProductViews.objects.get(pk=self.pipe.pk).count, 2)
        for product in (self.hidden, self.secret):
            self.assertEqual(self.api.post(reverse("product-view", args=[product.pk])).status_code, 404)
        self.api.post(reverse("group-view", args=[self.root.pk]))
        self.assertEqual(GroupViews.objects.get(pk=self.root.pk).count, 1)

    def test_admin_priority_edit(self):
        self.client.force_login(get_user_model().objects.create_superuser("merchandiser"))
        for model, obj in (("product", self.pipe), ("group", self.pipes)):
            url = reverse(f"admin:shop_{model}_changelist")
            response = self.client.get(url)
            self.assertContains(response, "Просмотры")
            forms = response.context["cl"].formset
            data = {field.html_name: field.value() for field in forms.management_form}
            for form in forms:
                data.update({field.html_name: field.value() for field in form})
                if form.instance.pk == obj.pk:
                    key = form["rating"].html_name
            data["_save"] = "1"
            self.assertEqual(self.client.post(url, {**data, key: 101}).status_code, 200)
            self.assertEqual(self.client.post(url, {**data, key: 20}).status_code, 302)
            obj.refresh_from_db()
            self.assertEqual(obj.rating, 20)
