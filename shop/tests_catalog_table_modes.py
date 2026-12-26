from io import BytesIO

from bs4 import BeautifulSoup
from django.test import TestCase

from shop.admin_catalog_forms import ProductAdminForm
from shop.admin_content_forms import NewsAdminForm
from shop.admin_html_support import sanitize_catalog_tables
from shop.models import Product
from shop.services.catalog_export import build_product_export_rows
from shop.services.catalog_import import import_products_from_workbook, workbook_bytes_from_headers_and_rows


SITE = '<table><tbody><tr><td>Length</td><td>45</td></tr></tbody></table>'
MANUAL = (
    '<table data-table-mode="manual" data-table-key="sample" border="1" style="border-style:solid">'
    '<colgroup><col style="width:28%"><col></colgroup><tbody><tr>'
    '<td>Density</td><td style="background-color:#ffdd55"><strong>40</strong></td></tr></tbody></table>'
)
SOURCE = '<table width="999"><tbody><tr><td>Density</td><td style="color:red">50</td></tr></tbody></table>'


class TableModeTests(TestCase):
    def setUp(self):
        self.product = Product.objects.create(
            name="Sample", sku="TABLE", currency="RUB", price=1,
            characteristics_html=SITE + MANUAL, assortment_html=MANUAL,
        )

    def _import(self, **fields):
        headers = ["sku", "name", "price", "currency", *fields]
        row = ["TABLE", "Sample", 2, "RUB", *fields.values()]
        return self._run_file(headers, [row])

    def _run_file(self, headers, rows):
        data = workbook_bytes_from_headers_and_rows(headers, rows)
        counters, issues = import_products_from_workbook(BytesIO(data))
        self.assertEqual(counters["products_updated"], 1)
        self.product.refresh_from_db()
        return issues

    def test_button_is_limited_to_product_editors(self):
        form = ProductAdminForm()
        for field in ("characteristics_html", "assortment_html"):
            config = form.fields[field].widget.get_mce_config({"id": "test"})
            self.assertIn("producttablemode", config["toolbar"])
            self.assertIn("producttablemode", config["external_plugins"])
            self.assertIn("tableautoheight", config["external_plugins"])
        news = NewsAdminForm().fields["content"].widget.get_mce_config({"id": "test"})
        self.assertNotIn("producttablemode", news["toolbar"])
        self.assertEqual(sanitize_catalog_tables(MANUAL), MANUAL)

    def test_old_sheet_updates_values_keeps_only_saved_styles_even_if_table_order_changed(self):
        for _ in range(2):
            issues = self._import(characteristics_html=SOURCE + SITE.replace("45", "55"), assortment_html=SOURCE)
            self.assertEqual(issues, [])
            for value in (self.product.characteristics_html, self.product.assortment_html):
                doc = BeautifulSoup(value, "html.parser")
                self.assertEqual(len(doc.select('table[data-table-mode="manual"]')), 1)
                self.assertEqual(doc.col["style"], "width:28%")
                self.assertEqual(doc.strong.get_text(), "50")
                self.assertIn("#ffdd55", doc.strong.parent["style"])
                self.assertNotIn("color:red", value)
                self.assertNotIn("999", value)
            self.assertIn("55", self.product.characteristics_html)

    def test_exported_key_disambiguates_identical_labels(self):
        self.product.characteristics_html = MANUAL + MANUAL.replace("sample", "other").replace("#ffdd55", "blue")
        self.product.save()
        headers, rows = build_product_export_rows(Product.objects.all())
        row = list(rows[0])
        pos = headers.index("characteristics_html")
        row[pos] = row[pos].replace("40", "65", 1).replace("blue", "red")
        self.assertEqual(self._run_file(headers, [row]), [])
        doc = BeautifulSoup(self.product.characteristics_html, "html.parser")
        self.assertEqual([x.get_text() for x in doc.select("strong")], ["65", "40"])
        self.assertIn("blue", doc.select("strong")[1].parent["style"])

    def test_promoted_header_keeps_editor_styles_but_changed_columns_require_review(self):
        header = "<tr><td>Характеристика</td><td>Value</td></tr>"
        self.product.assortment_html = MANUAL.replace("<tbody>", "<tbody>" + header)
        self.product.save()
        incoming = SOURCE.replace("<tbody>", "<tbody>" + header)
        self.assertEqual(self._import(assortment_html=incoming), [])
        self.assertIn("<strong>50</strong>", self.product.assortment_html)
        saved = self.product.assortment_html
        issues = self._import(assortment_html=incoming.replace("Value", "Unit"))
        self.assertEqual(issues[0]["code"], "manual_table_conflict")
        self.assertEqual(self.product.assortment_html, saved)

    def test_blank_or_changed_layout_does_not_erase_manual_field(self):
        for value in (None, " ", "plain text", SOURCE + SOURCE, SOURCE.replace("Density", "Size"),
                      SOURCE.replace("</tr>", "<td>extra</td></tr>"),
                      SOURCE.replace("50", '<a href="/abc">50</a>')):
            with self.subTest(value=value):
                issues = self._import(characteristics_html=value, assortment_html=SOURCE)
                self.assertEqual([i["code"] for i in issues], ["manual_table_conflict"])
                self.assertEqual(issues[0]["column"], "characteristics_html")
                self.assertEqual(issues[0]["row_number"], 2)
                self.assertEqual(self.product.characteristics_html, SITE + MANUAL)
                self.assertIn("50", self.product.assortment_html)
                self.assertEqual(self.product.price, 2)

    def test_stale_sheet_does_not_reactivate_disabled_formatting(self):
        self.product.assortment_html = SITE
        self.product.save()
        self.assertEqual(self._import(assortment_html=MANUAL), [])
        self.assertNotIn("data-table-", self.product.assortment_html)
        self.assertNotIn("style", self.product.assortment_html)
        self.assertEqual(self.product.characteristics_html, SITE + MANUAL)
