"""Use the saved editor table as a template, never a spreadsheet's inline CSS."""
from bs4 import BeautifulSoup


class TableConflict(ValueError):
    """Data cannot be matched to the saved formatting without guessing."""


def _text(cell):
    return " ".join(cell.get_text().split()) if cell else ""


def _signature(table):
    # TinyMCE and the importer can encode the same header as tbody/td or thead/th.
    labels = []
    for tr in table.find_all("tr"):
        row = tr.find_all(["td", "th"], recursive=False)
        layout = tuple((c.get("rowspan", "1"), c.get("colspan", "1")) for c in row)
        labels.append((layout, _text(row[0]).casefold() if row else ""))
    return tuple(labels)


def _match(template, candidates, saved_tables):
    signature = _signature(template)
    key = template.get("data-table-key")
    keyed = [table for table in candidates if key and table.get("data-table-key") == key]
    if keyed:
        matches = [table for table in keyed if _signature(table) == signature]
    else:
        matches = [t for t in candidates if not t.get("data-table-key") and _signature(t) == signature]
        if sum(_signature(t) == signature for t in saved_tables) != 1:
            raise TableConflict("у нескольких сохранённых таблиц одинаковые названия строк")
    if not signature or len(matches) != 1 or len(keyed) > 1:
        raise TableConflict("изменились строки или столбцы либо таблицу нельзя определить однозначно")
    return matches[0]


def _merge_table(template, source):
    if template.find("table") or source.find("table"):
        raise TableConflict("вложенные таблицы требуют ручной проверки")
    if _text(template.caption) != _text(source.caption):
        raise TableConflict("изменилась подпись таблицы")
    old_cells = template.find_all(["td", "th"])
    new_cells = source.find_all(["td", "th"])
    if len(old_cells) != len(new_cells):
        raise TableConflict("изменилось количество ячеек")
    for old, new in zip(old_cells, new_cells):
        if _references(old) != _references(new):
            raise TableConflict("изменились ссылки или изображения в ячейке")
        if _text(old) == _text(new):
            continue
        if old.name == "th" or new.name == "th" or old.find_parent("thead") or new.find_parent("thead"):
            raise TableConflict("изменились заголовки столбцов")
        # Preserve <strong>, <span> and other runs around edited values.
        original = [s for s in old.strings if s.strip()]
        incoming = [s for s in new.strings if s.strip()]
        if not original and not old.find() and len(incoming) == 1:
            old.string = str(incoming[0])
        elif len(original) == len(incoming):
            for dest, value in zip(original, incoming):
                dest.replace_with(str(value))
        else:
            raise TableConflict("изменилось сложное содержимое ячейки")


def _references(cell):
    return [(e.name, e.get("href"), e.get("src")) for e in cell.find_all(["a", "img"])]


def preserve_editor_tables(previous, incoming):
    """Reapply manual tables only when they are already enabled on this product."""
    if "data-table-mode" not in (previous or "") and "data-table-" not in (incoming or ""):
        return incoming
    saved = BeautifulSoup(previous or "", "html.parser")
    result = BeautifulSoup(incoming or "", "html.parser")
    saved_tables = saved.find_all("table")
    candidates = result.find_all("table")
    replacements = []
    for template in saved.select('table[data-table-mode="manual"]'):
        source = _match(template, candidates, saved_tables)
        if any(source is used for used, _ in replacements):
            raise TableConflict("несколько таблиц соответствуют одному набору строк")
        _merge_table(template, source)
        replacements.append((source, template))

    # A stale export must not reactivate a mode disabled since it was generated.
    for table in candidates:
        table.attrs.pop("data-table-mode", None)
        table.attrs.pop("data-table-key", None)
    for source, template in replacements:
        source.replace_with(template)
    return str(result) if incoming else incoming
