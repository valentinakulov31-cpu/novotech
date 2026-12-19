from functools import lru_cache

from django.conf import settings
from django.core.cache import cache
from django.db.models import F
from django.utils.crypto import salted_hmac
from redis import Redis
from redis.exceptions import RedisError

from shop.models import GroupViews, ProductViews


VIEW_WINDOW = 30 * 60


def ranked(queryset):
    return queryset.order_by("-rating", F("stats__count").desc(nulls_last=True), "id")


@lru_cache(maxsize=1)
def _redis(url):
    return Redis.from_url(url, socket_timeout=0.4, socket_connect_timeout=0.4)


def first_visit(request, kind, pk):
    agent = request.headers.get("User-Agent", "").lower()
    if not agent or any(tag in agent for tag in ("bot", "spider", "crawler", "preview", "headless")):
        return False
    address = request.META.get("REMOTE_ADDR", "")
    # Only trust the address appended by the local reverse proxy.
    if address in ("127.0.0.1", "::1"):
        address = request.headers.get("X-Forwarded-For", "").split(",")[-1].strip() or address
    visitor = salted_hmac("catalog-view", f"{address}|{agent}").hexdigest()
    key = f"catalog:view:{kind}:{pk}:{visitor}"
    if settings.CATALOG_VIEWS_REDIS_URL:
        try:
            return bool(_redis(settings.CATALOG_VIEWS_REDIS_URL).set(key, 1, nx=True, ex=VIEW_WINDOW))
        except RedisError:
            # A local window still limits refreshes during a Redis outage.
            pass
    return cache.add(key, 1, timeout=VIEW_WINDOW)


def increment_views(kind, pk):
    model = ProductViews if kind == "products" else GroupViews
    if not model.objects.filter(pk=pk).update(count=F("count") + 1):
        _, created = model.objects.get_or_create(pk=pk, defaults={"count": 1})
        if not created:
            model.objects.filter(pk=pk).update(count=F("count") + 1)
