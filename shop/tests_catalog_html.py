from bs4 import BeautifulSoup
from django.test import SimpleTestCase

from shop.services.catalog_html import normalize_assortment, normalize_catalog_html


class CatalogHtmlTests(SimpleTestCase):
    def test_assortment_only_converts_complete_key_value_blocks(self):
        source = "<b>Diameter</b>: 20, 40<br><b>Thickness</b>: 1.5"
        result = normalize_assortment(source)
        self.assertIn("<tr><td>Diameter:</td><td>20, 40</td></tr>", result)
        self.assertEqual(normalize_assortment(result), result)
        note = source + '<br><a href="/sizes">Notes</a>'
        self.assertEqual(normalize_assortment(note), note)

    def test_import_removes_layout_but_keeps_sections_and_data(self):
        source = """
        <div class="tpl_product_detail" itemscope="">
          <div class="h2">Features</div><table><tr>
          <td><h2>Usage</h2>Outside<p>&nbsp;</p></td>
          <td><table width="1000"><tbody><tr style="height: 500px"><td>
          <span style="font-size:30pt">Density</span></td><td colspan="2">80 kg/m<sup>3</sup></td>
          </tr><tr></tr></tbody></table></td></tr></table>
          <p><a href="/abc">Link</a> <img src="/a.png" width="100"></p>
        </div>"""
        value = normalize_catalog_html(source)
        doc = BeautifulSoup(value, "html.parser")
        self.assertEqual(len(doc.find_all("table")), 1)
        self.assertEqual(len(doc.find_all("tr")), 1)
        self.assertEqual([x.get_text() for x in doc.find_all("h2")], ["Features", "Usage"])
        self.assertEqual(doc.p.get_text(), "Outside")
        self.assertEqual(doc.sup.get_text(), "3")
        self.assertEqual(doc.select_one("td[colspan]")["colspan"], "2")
        self.assertEqual(doc.img["width"], "100")
        self.assertEqual(doc.a["href"], "/abc")
        self.assertFalse(doc.select("[style], [class], [itemscope], table[width]"))
        self.assertEqual(normalize_catalog_html(value), value)

    def test_import_promotes_headers_and_keeps_empty_cells(self):
        source = ("<table><tbody><tr><td>Техническая характеристика</td><td>Значение</td></tr>"
                  "<tr><td rowspan='2'>A</td><td></td></tr><tr><td>≥ 10</td></tr></tbody></table>")
        value = normalize_catalog_html(source)
        doc = BeautifulSoup(value, "html.parser")
        self.assertEqual(len(doc.select("thead th[scope=col]")), 2)
        self.assertEqual(len(doc.select("tbody td")), 3)
        self.assertEqual(doc.td["rowspan"], "2")
        self.assertIn("≥ 10", value)
        self.assertEqual(normalize_catalog_html(value), value)

    def test_plain_content_unchanged(self):
        for value in (None, "", "3 < 4", "<p>Small <em>note</em></p>"):
            self.assertEqual(normalize_catalog_html(value), value)
