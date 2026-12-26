"""Join catalog URLs with local delivery records and dated Webmaster observations."""
from datetime import date, datetime

from shop.models import IndexNowPage, YandexReport
from shop.services.indexnow import SITE
from shop.services.yandex_reports import EXCLUDED, INITIAL, REASONS, RECRAWL, SEARCH, TASK_LABELS

SEARCH_LABELS = {"found": "В поиске", "excluded": "Исключён", "unknown": "Нет данных"}
DELIVERY_LABELS = {
    "sent": "Есть отправка",
    "accepted": "Принято IndexNow",
    "processed": "Заявка обработана",
    "pending": "В очереди Вебмастера",
    "unconfirmed": "Без подтверждения",
    "errors": "Ошибки",
    "none": "Нет сведений об отправке",
}


def _search_status(path, pages):
    found = pages.get(SEARCH, {}).get(path)
    excluded = pages.get(EXCLUDED, {}).get(path)
    if found is None and excluded is None:
        return {"key": "unknown", "label": SEARCH_LABELS["unknown"]}
    # A later exclusion can supersede an older, separately uploaded search export.
    removed = excluded is not None and (found is None or (excluded["date"] or "") > (found["date"] or ""))
    key, entry = ("excluded", excluded) if removed else ("found", found)
    result = {"key": key, "label": SEARCH_LABELS[key],
              "date": date.fromisoformat(entry["date"]) if entry["date"] else None}
    if removed:
        reason = entry["reason"]
        result["reason"] = REASONS.get(reason, reason)
        if reason == "HTTP_ERROR" and entry["code"]:
            result["reason"] += " " + entry["code"]
        if entry["target"] != f"https://{SITE}{path}":
            result["target"] = entry["target"]
    return result


def _delivery(path, pages, record):
    flags = set()
    task = pages.get(RECRAWL, {}).get(path)
    initial = pages.get(INITIAL, {}).get(path)
    result = {}
    if task:
        state = task["state"]
        flags.add({"DONE": "processed", "FAILED": "errors", "IN_PROGRESS": "pending"}.get(state, "sent"))
        result.update(task=TASK_LABELS[state], added=datetime.fromisoformat(task["added"]), failed=state == "FAILED")
    if record and record.sent_at:
        flags.add("accepted")
        result["accepted"] = record.sent_at
    if record and record.failures:
        pending = record.last_status == 202
        flags.add("unconfirmed" if pending else "errors")
        result.update(retry=record.next_attempt, error="Проверка ключа" if pending else (
            f"Ошибка HTTP {record.last_status}" if record.last_status else "Нет связи с Яндексом"))
    elif initial and not result.get("accepted"):
        result["initial"] = datetime.fromisoformat(initial["added"])
        if not task:
            flags.add("unconfirmed")
    if task or result.get("accepted") or initial or (record and record.last_status == 202):
        flags.add("sent")
    if "sent" not in flags:
        flags.add("none")
    result["flags"] = flags
    return result


def report_rows(products):
    reports = YandexReport.objects.in_bulk()
    pages = {kind: report.pages for kind, report in reports.items()}
    items = list(products.values("pk", "name", "sku", "slug", "is_hidden", "brand__is_hidden", "seo_robots"))
    paths = [f"/product/{item['slug']}" for item in items]
    records = IndexNowPage.objects.in_bulk(paths)
    rows = []
    for product, path in zip(items, paths):
        rows.append({
            "product": product, "url": f"https://{SITE}{path}",
            "hidden": product["is_hidden"] or product["brand__is_hidden"],
            "noindex": "noindex" in (product["seo_robots"] or "").lower(),
            "search": _search_status(path, pages),
            "delivery": _delivery(path, pages, records.get(path)),
        })
    return rows, reports
