"""Existence checks for locally managed files only, never remote requests."""
from pathlib import Path
from urllib.parse import unquote

from django.conf import settings


def public_url(url):
    if not isinstance(url, str) or not url.startswith("/static/"):
        return url
    name = unquote(url[8:].split("?", 1)[0].split("#", 1)[0])
    if not name or "\\" in name or "\x00" in name or any(part in ("", ".", "..") for part in name.split("/")):
        return None
    try:
        return url if (Path(settings.MEDIA_ROOT) / name).is_file() else None
    except OSError:
        return None


def public_images(urls):
    if not isinstance(urls, list):
        return public_url(urls)
    return [url for url in urls if public_url(url)]


def available(items):
    return [item for item in items if public_url(item.url)]
