"""Compare committed public product content, not saves, view counts or import IDs."""
import hashlib
import json
import logging
import re
from time import monotonic

from shop.seo import build_product_seo
from shop.sitemaps import ProductPagesSitemap
from shop.services.public_assets import available, public_images


log = logging.getLogger(__name__)


def _gallery(items):
    return [(item.url, item.title, item.file_kind) for item in available(items.all())]


def _fingerprint(product, seo):
    payload = {
        "product": [product.sku, product.name, str(product.price), product.currency, product.available,
                    product.description, product.characteristics_html, product.assortment_html, public_images(product.media)],
        "seo": seo,
        "brand": [product.brand.slug, product.brand.name] if product.brand else None,
        "group": [product.group.slug, product.group.name] if product.group else None,
        "media": [(m.url, m.alt_text, m.is_primary, m.variants) for m in available(product.media_files.all())],
        "gallery": _gallery(product.gallery_items),
        "shared": _gallery(product.shared_gallery.items) if product.shared_gallery else [],
        "certificates": [(c.url, c.title) for c in available(product.certificates.all())],
        "attributes": sorted((a.characteristic.name, a.characteristic.unit or "", a.value or "")
                             for a in product.characteristics.all()),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def public_products(ids=None):
    sitemap = ProductPagesSitemap()
    products = (sitemap.items().select_related("group", "brand", "shared_gallery")
                .prefetch_related("media_files", "gallery_items", "shared_gallery__items",
                                  "certificates", "characteristics__characteristic"))
    pages = {}
    if ids is not None:
        products = products.filter(pk__in=ids)
    for product in products.iterator(chunk_size=200):
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", product.slug or ""):
            continue
        path = sitemap.location(product)
        try:
            seo = build_product_seo(product)
        except (ValueError, KeyError, AttributeError, IndexError):
            log.warning("Invalid product SEO template: id=%s", product.pk)
            continue
        if seo["canonical_url"] == path and "none" not in re.split(r"[,\s]+", seo["robots"].lower()):
            pages[path] = _fingerprint(product, seo)
    return pages


class ProductSnapshot:
    """Keep only digests in RAM; periodically catch writes that bypass save()."""

    def __init__(self):
        self.revisions = {}
        self.pages = {}
        self.refresh_at = 0

    def read(self):
        now = monotonic()
        sitemap = ProductPagesSitemap()
        revisions = {
            sitemap.location(product): (product.pk, product.modified)
            for product in sitemap.items().only("id", "slug").order_by("pk")
        }
        if now >= self.refresh_at:
            self.pages = public_products()
            self.refresh_at = now + 600
        elif revisions != self.revisions:
            changed = [pk for path, (pk, stamp) in revisions.items()
                       if self.revisions.get(path) != (pk, stamp)]
            current = {path: digest for path, digest in self.pages.items()
                       if path in revisions and revisions[path] == self.revisions.get(path)}
            current.update(public_products(changed))
            self.pages = current
        self.revisions = revisions
        return self.pages
