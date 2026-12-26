"""Extract a small allow-list of factual attributes, never supplier marketing text."""
import re
from functools import lru_cache
from html.parser import HTMLParser


class SpecRows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.cells = []
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.cells = []
        if tag in ("td", "th"):
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.cells.append(" ".join("".join(self.cell).split()))
            self.cell = None
        if tag == "tr" and len(self.cells) >= 2:
            self.rows.append(self.cells[:2])


LABELS = {
    "номинальная плотность": "Номинальная плотность",
    "толщина": "Толщина",
    "толщины": "Толщина",
    "ширина": "Ширина",
    "длина": "Длина",
    "диаметр": "Диаметр",
    "тип продукта": "Тип",
    "материал": "Материал",
    "цвет": "Цвет",
}
UNITS = {"м", "мм", "см", "мкм", "кг/м³", "кг/м3"}


@lru_cache(maxsize=512)
def product_facts(specs, assortment):
    parser = SpecRows()
    try:
        parser.feed(specs)
        parser.feed(assortment)
        parser.close()
    except (ValueError, AssertionError):
        return ()
    facts = {}
    for key, value in parser.rows:
        label, _, unit = key.rstrip(":").lower().partition(",")
        label = LABELS.get(label.strip())
        unit = unit.strip()
        if not label or not value or len(value) > 46 or (unit and unit not in UNITS):
            continue
        if not any(char.isalnum() for char in value) or value.casefold() in {"нет данных", "н/д", "n/a"}:
            continue
        if re.search(r"[@<>*]|https?:|www\.|\d{7}|\+7\b", value, re.I):
            continue
        if unit and re.fullmatch(r"[\d ,./–-]+", value):
            value += " " + unit
        facts.setdefault(label, f"{label}: {value}")
    return tuple(sorted(facts.values(), key=lambda s: not s.startswith("Номинальная плотность:")))[:2]
