"""IndexNow transport and durable delivery of changed product URLs."""
import json
import re
from datetime import timedelta
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from django.db import transaction
from django.utils import timezone

from shop.models import IndexNowPage
from shop.services.indexnow_catalog import public_products


SITE = "nvt24.ru"
ENDPOINT = "https://yandex.com/indexnow"
COOLDOWN = timedelta(minutes=10)
BATCH_SIZE = 500


def read_key(directory=Path("/srv/indexnow")):
    files = list(directory.glob("*.txt"))
    if len(files) != 1 or not re.fullmatch("[0-9a-f]{32}", files[0].stem):
        raise ValueError("Expected one IndexNow proof file")
    key = files[0].read_text(encoding="ascii").strip()
    if key != files[0].stem:
        raise ValueError("IndexNow proof file does not match its name")
    return key


def submit(paths, key):
    body = {"host": SITE, "key": key, "urlList": [f"https://{SITE}{path}" for path in paths]}
    request = Request(ENDPOINT, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=15) as response:
            return response.status
    except HTTPError as exc:
        return exc.code
    except (OSError, HTTPException):
        return 0


@transaction.atomic
def initialize():
    if IndexNowPage.objects.exists():
        raise ValueError("Refusing to overwrite an existing IndexNow baseline")
    pages = public_products()
    IndexNowPage.objects.bulk_create([IndexNowPage(path=p, fingerprint=d) for p, d in pages.items()])
    return len(pages)


@transaction.atomic
def _claim(pages):
    now = timezone.now()
    existing = dict(IndexNowPage.objects.values_list("path", "fingerprint"))
    missing = existing.keys() - pages.keys()
    if missing:
        # Never submit hidden or removed cards. A later republication is a new change.
        inactive = IndexNowPage.objects.filter(pk__in=missing)
        # A baseline with no requests is disposable. Keep real delivery history.
        inactive.filter(next_attempt__lte=now, sent_at=None, last_status=None, failures=0).delete()
        inactive.exclude(fingerprint="").update(fingerprint="")
    dirty = [path for path, digest in pages.items() if existing.get(path) != digest]
    if not dirty:
        return []
    new = pages.keys() - existing.keys()
    if new:
        IndexNowPage.objects.bulk_create(
            [IndexNowPage(path=path, next_attempt=now) for path in new], ignore_conflicts=True,
        )
    due = (IndexNowPage.objects.select_for_update(skip_locked=True)
           .filter(pk__in=dirty, next_attempt__lte=now).order_by("next_attempt", "path"))
    batch = []
    for row in due:
        if row.path in pages and pages[row.path] != row.fingerprint:
            batch.append(row)
            if len(batch) == BATCH_SIZE:
                break
    # Reserve before leaving the transaction. Never hold a DB lock during HTTP.
    if batch:
        IndexNowPage.objects.filter(pk__in=[r.path for r in batch]).update(next_attempt=now + COOLDOWN)
    return batch


def deliver_changes(key, *, pages=None):
    if pages is None:
        pages = public_products()
    batch = _claim(pages)
    if not batch:
        return 0, None

    status = submit([row.path for row in batch], key)
    now = timezone.now()
    for row in batch:
        row.last_status = status
        if status == 200:
            row.fingerprint = pages[row.path]
            row.sent_at = now
            row.failures = 0
            row.next_attempt = now + COOLDOWN
        else:
            # 202 is pending key verification; do not mark it as delivered.
            row.failures += 1
            delay = min(360, 10 * 2 ** min(row.failures - 1, 6))
            row.next_attempt = now + timedelta(minutes=delay)
    IndexNowPage.objects.bulk_update(
        batch, ["fingerprint", "sent_at", "last_status", "failures", "next_attempt"]
    )
    return len(batch), status
