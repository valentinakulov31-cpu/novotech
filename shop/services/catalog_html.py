"""Normalize imported catalogue markup, not hand-authored editor settings."""
import re

from bs4 import BeautifulSoup


_PRESENTATION = {
    "style", "class", "width", "height", "cellspacing", "cellpadding", "border",
    "bgcolor", "valign", "align", "nowrap", "itemtype", "itemscope", "itemprop",
}
_HEADERS = {"техническая характеристика", "характеристика", "способ нанесения"}


def _empty(tag):
    return not tag.get_text(strip=True) and not tag.find(["img", "video", "audio", "iframe", "table", "hr"])


def _unwrap_layout(soup, table):
    # A two-column page layout is not a data grid. Keep each section in reading order.
    for cell in list(table.find_all(["td", "th"])):
        if cell.find_parent("table") is not table:
            continue
        for node in list(cell.contents):
            if node.name is None and node.strip():
                node = node.wrap(soup.new_tag("p"))
            table.insert_before(node.extract())
    table.decompose()


def _table(soup, table):
    rows = [r for r in table.find_all("tr") if r.find_parent("table") is table]
    for row in rows:
        if not row.find(["td", "th"]) and _empty(row):
            row.decompose()
    rows = [r for r in rows if r.parent]
    if not rows:
        return
    for colgroup in table.find_all("colgroup"):
        if not colgroup.get_text(strip=True):
            colgroup.decompose()
    cells = rows[0].find_all(["th", "td"], recursive=False)
    if not cells or table.thead:
        return
    first = " ".join(cells[0].stripped_strings).casefold()
    if first in _HEADERS or (not first and len(cells) >= 3 and cells[1].find(["h3", "strong"])):
        head = soup.new_tag("thead")
        (table.tbody or rows[0]).insert_before(head)
        head.append(rows[0].extract())
        for cell in cells:
            cell.name = "th"
            cell["scope"] = "col"


def normalize_assortment(value):
    if not value or "<b>" not in value:
        return normalize_catalog_html(value)
    parts = re.split(r"<br\s*/?>", value, flags=re.I)
    rows = []
    for line in parts:
        if not line.strip():
            continue
        match = re.fullmatch(r"\s*<b>([^<>]+?)</b>\s*:\s*([^<>]+?)\s*", line)
        if not match:
            return normalize_catalog_html(value)
        rows.append(f"<tr><td>{match[1]}:</td><td>{match[2]}</td></tr>")
    return "<table><tbody>" + "".join(rows) + "</tbody></table>"


def normalize_catalog_html(value):
    if not value or not re.search(r"<table\b|tpl_product_detail", value, re.I):
        return value
    soup = BeautifulSoup(value, "html.parser")
    parsed_page = bool(soup.select_one(".tpl_product_detail"))
    if parsed_page:
        for title in soup.select("div.h2"):
            title.name = "h2"
        for table in list(soup.find_all("table")):
            if table.find(["table", "h2"]):
                _unwrap_layout(soup, table)
        for div in reversed(soup.find_all("div")):
            if div.get("class") and "tpl_product_specifications" in div["class"]:
                div.name = "p"
            elif _empty(div):
                div.decompose()
            else:
                div.unwrap()

    for table in soup.find_all("table"):
        _table(soup, table)
    for el in soup.find_all(True):
        if el.decomposed:
            continue
        if el.name == "img" or not (parsed_page or el.name == "table" or el.find_parent("table")):
            continue
        for key in _PRESENTATION.intersection(el.attrs):
            del el[key]
        if el.name == "span" and not el.attrs:
            el.unwrap()
        elif el.name in ("h2", "h3", "h4") and el.find_parent(["th", "td"]):
            el.name = "strong"
        elif el.name == "p" and _empty(el):
            el.decompose()
    return str(soup).strip()
