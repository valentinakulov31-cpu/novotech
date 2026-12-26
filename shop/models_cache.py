import uuid

from django.db import models
from django.utils import timezone


class CatalogCacheVersion(models.Model):
    """One database token shared by all API and import worker processes."""

    token = models.UUIDField(default=uuid.uuid4, editable=False)

    class Meta:
        db_table = "catalog_cache_version"


class IndexNowPage(models.Model):
    """Last accepted public content and a durable per-URL retry lease."""

    path = models.CharField(max_length=280, primary_key=True)
    fingerprint = models.CharField(max_length=64, blank=True)
    next_attempt = models.DateTimeField(default=timezone.now)
    failures = models.PositiveIntegerField(default=0)
    last_status = models.PositiveSmallIntegerField(null=True)
    sent_at = models.DateTimeField(null=True)


class YandexReport(models.Model):
    """Last complete Webmaster snapshot per report, separate from the delivery queue."""

    kind = models.CharField(max_length=24, primary_key=True)
    pages = models.JSONField(default=dict)
    source = models.CharField(max_length=32)
    updated_at = models.DateTimeField(auto_now=True)
