"""Import complete Yandex reports, never treating a missing URL as a negative result."""
import csv
import io
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

from django.db import transaction

from shop.models import YandexReport
from shop.services.indexnow import SITE

SEARCH = "search"
EXCLUDED = "excluded"
RECRAWL = "recrawl"
INITIAL = "initial_indexnow"
TASK_LABELS = {
    "DONE": "Заявка обработана",
    "IN_PROGRESS": "В очереди",
    "FAILED": "Ошибка обхода",
    "SUBMITTED": "Заявка отправлена",
}
REASONS = {
    "DUPLICATE": "Дубль",
    "META_NO_INDEX": "Запрет индексации (noindex)",
    "HTTP_ERROR": "Ошибка HTTP",
    "LOW_DEMAND": "Малоценная или маловостребованная страница",
    "REDIRECT_NOTSEARCHABLE": "Перенаправление",
    "ROBOTS_DISALLOWED": "Запрет в robots.txt",
    "NOTHING_FOUND": "Роботу неизвестна страница",
    "OTHER": "Другая причина",
}


def product_path(url):
    # Do not transfer a search status from a different host, old URL or variant.
    if not isinstance(url, str):
        raise ValueError("Нет адреса страницы.")
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc != SITE or parts.query or parts.fragment:
        return None
    if re.fullmatch(r"/product/[a-zA-Z0-9_-]{1,255}", parts.path):
        return parts.path
    return None


def read_csv_report(upload, kind):
    if upload.size > 8 * 1024 * 1024:
        raise ValueError("Отчёт больше 8 МБ.")
    try:
        reader = csv.DictReader(io.StringIO(upload.read().decode("utf-8-sig"), newline=""), strict=True)
        headers = {"url", "lastAccess", "title"}
        if kind == EXCLUDED:
            headers.update(("status", "target", "httpCode"))
        elif kind == RECRAWL:
            headers = {"url", "added", "state"}
        if set(reader.fieldnames or []) != headers:
            raise ValueError("Проверьте тип выгрузки и заголовки CSV.")
        pages = {}
        has_site = False
        for row in reader:
            if None in row or None in row.values() or not row["url"]:
                raise ValueError("В CSV есть неполная строка.")
            path = product_path(row["url"])
            if not row["url"].startswith(f"https://{SITE}/"):
                raise ValueError(f"Выгрузка не соответствует сайту https://{SITE}/.")
            has_site = True
            if not path:
                continue
            if kind == RECRAWL:
                stamp = datetime.fromisoformat(row["added"])
                if stamp.tzinfo is None or row["state"] not in TASK_LABELS:
                    raise ValueError("Укажите часовой пояс и статус заявки.")
                task = {"added": stamp.astimezone(timezone.utc).isoformat(), "state": row["state"]}
                _merge_task(pages, path, task)
                continue
            if path in pages:
                raise ValueError("В выгрузке повторяются адреса. Нужен отчёт за один период.")
            date = datetime.strptime(row["lastAccess"], "%d.%m.%Y").date() if row["lastAccess"] else None
            entry = {"date": date.isoformat() if date else None}
            if kind == EXCLUDED:
                if not re.fullmatch(r"[A-Z0-9_]{1,80}", row["status"]):
                    raise ValueError("Неизвестный формат причины исключения.")
                entry.update(reason=row["status"], code=row["httpCode"][:3], target=row["target"][:500])
            pages[path] = entry
    except (csv.Error, UnicodeError) as exc:
        raise ValueError("Нужен CSV в кодировке UTF-8 из Яндекс Вебмастера.") from exc
    if not has_site or (kind == RECRAWL and not pages):
        raise ValueError(f"Нет страниц https://{SITE}/. Проверьте сайт в Вебмастере.")
    return pages


def _merge_task(pages, path, task):
    old = pages.get(path)
    if not old or task["added"] > old["added"]:
        pages[path] = task
    elif task["added"] == old["added"] and old["state"] not in ("DONE", "FAILED"):
        if old["state"] == "SUBMITTED" or task["state"] != "SUBMITTED":
            pages[path] = task


@transaction.atomic
def store_reports(reports, source):
    for kind, pages in reports.items():
        if kind == RECRAWL:
            # The API's queue rolls over. Preserve older submissions and ignore stale retries.
            previous = YandexReport.objects.select_for_update().filter(pk=kind).first()
            merged = previous.pages if previous else {}
            for path, task in pages.items():
                _merge_task(merged, path, task)
            pages = merged
        YandexReport.objects.update_or_create(pk=kind, defaults={"pages": pages, "source": source})
