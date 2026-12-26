"""Read-only Yandex Webmaster API client. Never called by web requests."""
import json
from datetime import datetime, timezone
from urllib.request import HTTPRedirectHandler, Request, build_opener

from shop.services.indexnow import SITE
from shop.services.yandex_reports import RECRAWL, SEARCH, product_path, store_reports

API = "https://api.webmaster.yandex.net/v4"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _get(path, token):
    request = Request(API + path, headers={"Authorization": f"OAuth {token}", "Accept": "application/json"})
    with build_opener(NoRedirect).open(request, timeout=20) as response:
        return json.load(response)


def _timestamp(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("Missing timezone")
    return stamp.astimezone(timezone.utc)


def _search_pages(host, token):
    pages = {}
    seen = set()
    count = None
    while count is None or len(seen) < count:
        data = _get(f"{host}/search-urls/in-search/samples?limit=100&offset={len(seen)}", token)
        if not isinstance(data["samples"], list) or type(data["count"]) is not int:
            raise ValueError("Invalid search report")
        if count is None:
            count = data["count"]
        if not 0 <= count <= 50000 or data["count"] != count or (count and not data["samples"]):
            raise ValueError("Incomplete search report")
        for sample in data["samples"]:
            url = sample["url"]
            if url in seen or len(seen) >= count:
                raise ValueError("Inconsistent search pagination")
            seen.add(url)
            path = product_path(url)
            if path:
                stamp = datetime.fromisoformat(sample["last_access"])
                pages[path] = {"date": stamp.date().isoformat()}
    return pages


def _tasks(host, token):
    tasks = {}
    for offset in range(0, 50000, 50):
        batch = _get(f"{host}/recrawl/queue?limit=50&offset={offset}", token)["tasks"]
        if not isinstance(batch, list):
            raise ValueError("Invalid recrawl report")
        for task in batch:
            path = product_path(task["url"])
            if not path or not task.get("added_time"):
                continue
            added = _timestamp(task["added_time"]).isoformat()
            if task["state"] not in {"DONE", "IN_PROGRESS", "FAILED"}:
                raise ValueError("Unknown task state")
            if path not in tasks or added > tasks[path]["added"]:
                tasks[path] = {"added": added, "state": task["state"]}
        if len(batch) < 50:
            return tasks
    raise ValueError("Too many recrawl tasks")


def sync_webmaster(token):
    user = int(_get("/user", token)["user_id"])
    host = f"/user/{user}/hosts/https:{SITE}:443"
    pages = _search_pages(host, token)
    tasks = _tasks(host, token)
    store_reports({SEARCH: pages, RECRAWL: tasks}, "API")
    return len(pages), len(tasks)
