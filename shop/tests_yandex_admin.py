from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from shop.models import Brand, IndexNowPage, Product, YandexReport
from shop.services.yandex_reports import EXCLUDED, INITIAL, RECRAWL, SEARCH, store_reports
from shop.services.yandex_status import report_rows
from shop.services.yandex_webmaster import sync_webmaster


def csv_file(text):
    return SimpleUploadedFile("result.csv", text.encode("utf-8-sig"), content_type="text/csv")


class YandexAdminTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser(username="seo")
        self.client.force_login(self.user)
        self.path = reverse("admin:shop_product_yandex")
        self.pipe = Product.objects.create(name="Труба", slug="pipe", sku="456", price=0, currency="RUB")
        self.other = Product.objects.create(name="Мат", slug="mat", sku="123", price=0, currency="RUB")

    def test_controls_in_list_and_product_card(self):
        listing = self.client.get(reverse("admin:shop_product_changelist"))
        self.assertContains(listing, self.path)
        IndexNowPage.objects.create(path="/product/pipe", sent_at=timezone.now(), last_status=200)
        edit = self.client.get(reverse("admin:shop_product_change", args=[self.pipe.pk]))
        self.assertContains(edit, "Принято IndexNow")
        self.assertContains(edit, "Отчёт и даты сверки")
        self.assertContains(edit, "Нет данных")
        self.assertContains(self.client.get(reverse("admin:shop_product_add")), "после публикации")

    def test_csv_search_exclusions_and_unknown_are_independent_from_sending(self):
        response = self.client.post(self.path, {
            SEARCH: csv_file('"url","lastAccess","title"\n"https://nvt24.ru/product/pipe","22.12.2026","Труба"\n'
                             '"https://nvt24.ru/product/mat?x=3","12.12.2026","Мат"'),
            EXCLUDED: csv_file("lastAccess,title,url,httpCode,status,target\n"
                               "12.12.2026,,https://nvt24.ru/product/mat,200,DUPLICATE,https://nvt24.ru/"),
        })
        self.assertRedirects(response, self.path)
        response = self.client.get(self.path, {"search": "excluded"})
        self.assertContains(response, "Дубль")
        self.assertNotContains(response, "Труба")
        self.assertEqual(response.context["totals"], {"all": 2, "found": 1, "excluded": 1, "sent": 0, "unknown": 0})
        for q in ["тРУБА", "456", "pipe"]:
            response = self.client.get(self.path, {"q": q})
            self.assertContains(response, "22.12.2026")
            self.assertEqual(response.context["page"].paginator.count, 1)
        self.assertFalse(IndexNowPage.objects.exists())
        self.pipe.slug = "new-pipe"
        self.pipe.save()
        self.assertContains(self.client.get(self.path, {"search": "unknown"}), "Труба")

    def test_invalid_upload_does_not_replace_good_snapshot(self):
        store_reports({SEARCH: {"/product/pipe": {"date": None}}}, "CSV")
        response = self.client.post(self.path, {
            SEARCH: csv_file("url,lastAccess,title\nhttps://nvt24.ru/product/mat,12.12.2026,Mat"),
            EXCLUDED: csv_file("lastAccess,title,url,httpCode,status,target\n"
                               "12.12.2026,,https://wrong.ru/product/mat,404,HTTP_ERROR,"),
        })
        self.assertContains(response, "Проверьте CSV")
        self.assertEqual(YandexReport.objects.get().pages, {"/product/pipe": {"date": None}})

    def test_permissions(self):
        staff = get_user_model().objects.create_user(username="viewer", is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(self.path).status_code, 403)
        staff.user_permissions.add(Permission.objects.get(codename="view_product"))
        self.assertNotContains(self.client.get(self.path), "Загрузить отчёты")
        self.assertEqual(self.client.post(self.path).status_code, 403)

    def test_baseline_pending_and_processed_are_not_search_results(self):
        record = IndexNowPage.objects.create(path="/product/pipe", fingerprint="a" * 64)
        self.assertEqual(self.client.get(self.path).context["totals"]["sent"], 0)
        added = timezone.now().isoformat()
        store_reports({RECRAWL: {"/product/mat": {"added": added, "state": "DONE"}},
                       INITIAL: {"/product/pipe": {"added": added}}}, "CSV")
        response = self.client.get(self.path, {"delivery": "processed"})
        self.assertEqual(response.context["totals"]["sent"], 1)
        self.assertContains(response, "Заявка обработана")
        self.assertEqual(response.context["totals"]["unknown"], 2)
        self.assertEqual(response.context["page"].paginator.count, 1)
        self.assertContains(self.client.get(self.path, {"delivery": "unconfirmed"}), "без подтверждения (202)")
        record.last_status = 429
        record.failures = 1
        record.save()
        self.assertContains(self.client.get(self.path, {"delivery": "errors"}), "Ошибка HTTP 429")

    def test_late_pending_copy_cannot_replace_a_completed_task(self):
        task = {"added": timezone.now().isoformat(), "state": "DONE"}
        store_reports({RECRAWL: {"/product/pipe": task}}, "API")
        store_reports({RECRAWL: {"/product/pipe": dict(task, state="IN_PROGRESS")}}, "CSV")
        self.assertEqual(YandexReport.objects.get(pk=RECRAWL).pages["/product/pipe"], task)

    def test_recrawl_csv_merges_duplicates_and_does_not_infer_search_state(self):
        url = "https://nvt24.ru/product/pipe"
        data = (f"url,added,state\n{url},2026-12-27T11:04:00+07:00,DONE\n"
                f"{url},2026-12-27T04:04:00Z,IN_PROGRESS")
        self.assertRedirects(self.client.post(self.path, {RECRAWL: csv_file(data)}), self.path)
        report = YandexReport.objects.get(pk=RECRAWL)
        self.assertEqual(report.pages, {"/product/pipe": {"added": "2026-12-27T04:04:00+00:00", "state": "DONE"}})
        bad = self.client.post(self.path, {RECRAWL: csv_file(data.replace("+07:00", ""))})
        self.assertContains(bad, "Проверьте CSV")
        self.assertEqual(self.client.get(self.path).context["totals"]["found"], 0)

    def test_latest_observation_wins_over_last_visit(self):
        store_reports({EXCLUDED: {"/product/pipe": {"date": "2026-12-20", "reason": "OTHER", "target": ""}}}, "CSV")
        store_reports({SEARCH: {"/product/pipe": {"date": "2026-12-15"}}}, "API")
        rows, _ = report_rows(Product.objects.filter(pk=self.pipe.pk))
        self.assertEqual(rows[0]["search"]["key"], "found")

    def test_hidden_and_hidden_brand_are_not_in_public_totals(self):
        self.pipe.is_hidden = True
        self.pipe.save()
        self.other.brand = Brand.objects.create(name="Hidden", is_hidden=True)
        self.other.save()
        self.assertEqual(self.client.get(self.path).context["totals"]["all"], 0)
        self.assertEqual(self.client.get(self.path, {"visibility": "hidden"}).context["totals"]["all"], 2)

    def test_no_per_product_queries(self):
        with self.assertNumQueries(3):
            rows, _ = report_rows(Product.objects.all())
        self.assertEqual(len(rows), 2)


class YandexWebmasterTests(TestCase):
    @patch("shop.services.yandex_webmaster._get")
    def test_paginated_reports_task_deduplication(self, get):
        date = "2026-12-15T00:00:00,000+0300"
        url = "https://nvt24.ru/product/pipe"
        get.side_effect = [
            {"user_id": 12},
            {"count": 2, "samples": [{"url": url, "last_access": date}]},
            {"count": 2, "samples": [{"url": "https://nvt24.ru/", "last_access": date}]},
            {"tasks": [{"url": url, "added_time": date, "state": "DONE"},
                       {"url": url, "added_time": "2026-12-13T10:00:00Z", "state": "FAILED"}]},
        ]
        self.assertEqual(sync_webmaster("test"), (1, 1))
        self.assertIn("offset=1", get.call_args_list[2].args[0])
        self.assertEqual(YandexReport.objects.get(pk=SEARCH).pages["/product/pipe"]["date"], "2026-12-15")
        self.assertEqual(YandexReport.objects.get(pk=RECRAWL).pages["/product/pipe"]["state"], "DONE")

    @patch("shop.services.yandex_webmaster._get")
    def test_incomplete_report_is_not_published(self, get):
        store_reports({SEARCH: {"/product/pipe": {"date": None}}}, "CSV")
        get.side_effect = [{"user_id": 12}, {"count": 1, "samples": []}]
        with self.assertRaises(ValueError):
            sync_webmaster("test")
        self.assertEqual(YandexReport.objects.get().source, "CSV")
