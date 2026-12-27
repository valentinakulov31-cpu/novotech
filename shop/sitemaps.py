from django.contrib.sitemaps import Sitemap
from django.db.models import F, Max
from django.db.models.functions import Coalesce, Greatest

from shop.models import Brand, News, Product, PUBLISH_STATUS_PUBLISHED
from shop.services.catalog_visibility import public_groups


class StaticPagesSitemap(Sitemap):
    protocol = "https"
    changefreq = "weekly"
    priority = 0.7

    def items(self):
        pages = (
            {"location": "/", "priority": 1.0, "changefreq": "daily"},
            {"location": "/catalog", "priority": 0.9, "changefreq": "daily"},
            {"location": "/about", "priority": 0.6, "changefreq": "monthly"},
            {"location": "/news", "priority": 0.7, "changefreq": "daily"},
            {"location": "/contacts", "priority": 0.8, "changefreq": "monthly"},
            {"location": "/personal-data", "priority": 0.3, "changefreq": "yearly"},
            {"location": "/privacy-policy", "priority": 0.3, "changefreq": "yearly"},
        )
        if News.objects.filter(status=PUBLISH_STATUS_PUBLISHED).exists():
            return pages
        return tuple(page for page in pages if page["location"] != "/news")

    def location(self, item):
        return item["location"]

    def priority(self, item):
        return item["priority"]

    def changefreq(self, item):
        return item["changefreq"]


class CatalogSitemap(Sitemap):
    protocol = "https"
    changefreq = "weekly"

    def with_product_dates(self, queryset):
        latest = Max("products__content_updated_at", default=F("content_updated_at"))
        return queryset.annotate(modified=Greatest("content_updated_at", latest)).order_by("name", "id")

    def lastmod(self, obj):
        return obj.modified

    def get_latest_lastmod(self):
        return self.items().aggregate(latest=Max("modified"))["latest"]


class GroupPagesSitemap(CatalogSitemap):
    priority = 0.8

    def items(self):
        return self.with_product_dates(public_groups().exclude(seo_robots__icontains="noindex"))

    def location(self, obj):
        return f"/group/{obj.slug}"


class ProducerPagesSitemap(CatalogSitemap):
    priority = 0.7

    def items(self):
        return self.with_product_dates(Brand.objects.visible().exclude(slug__isnull=True).exclude(slug=""))

    def location(self, obj):
        return f"/brand/{obj.slug}"


class ProductPagesSitemap(CatalogSitemap):
    priority = 0.8
    limit = 2000

    def items(self):
        return (Product.objects.visible()
                .exclude(seo_robots__icontains="noindex")
                .annotate(modified=Greatest("content_updated_at",
                    Coalesce("group__content_updated_at", "content_updated_at"),
                    Coalesce("brand__content_updated_at", "content_updated_at")))
                .order_by("name", "id"))

    def location(self, obj):
        return f"/product/{obj.slug}"


class NewsPagesSitemap(Sitemap):
    protocol = "https"
    changefreq = "monthly"
    priority = 0.6

    def items(self):
        return News.objects.filter(status=PUBLISH_STATUS_PUBLISHED).order_by("-published_at", "-updated_at", "-id")

    def location(self, obj):
        return f"/news/{obj.slug}"

    def lastmod(self, obj):
        return obj.updated_at or obj.published_at


SITEMAPS = {
    "static": StaticPagesSitemap,
    "groups": GroupPagesSitemap,
    "producers": ProducerPagesSitemap,
    "products": ProductPagesSitemap,
    "news": NewsPagesSitemap,
}
