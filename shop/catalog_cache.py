import uuid

from django.db.models.functions import Now

from shop.models_cache import CatalogCacheVersion


def catalog_cache_version():
    return CatalogCacheVersion.objects.filter(pk=1).values_list("token", flat=True).first() or "initial"


def invalidate_catalog_cache(*, using="default"):
    versions = CatalogCacheVersion.objects.using(using)
    token = uuid.uuid4()
    if not versions.filter(pk=1).update(token=token):
        versions.get_or_create(pk=1, defaults={"token": token})


def catalog_changed(sender, *, instance, using, raw=False, created=False, **kwargs):
    if not raw and (not created or getattr(instance, "rating", 0)):
        invalidate_catalog_cache(using=using)


def product_content_changed(sender, *, instance, using, raw=False, **kwargs):
    if raw:
        return
    from shop.models import Product

    products = Product.objects.using(using)
    if hasattr(instance, "gallery_id"):
        products = products.filter(shared_gallery_id=instance.gallery_id)
    else:
        products = products.filter(pk=instance.product_id)
    if products.update(content_updated_at=Now()):
        invalidate_catalog_cache(using=using)
