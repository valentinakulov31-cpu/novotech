from django.apps import AppConfig


class ShopConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'shop'

    def ready(self):
        from django.db.models.signals import post_delete, post_save
        from shop.catalog_cache import catalog_changed, product_content_changed
        from shop.models import (Brand, Group, Product, ProductCertificate, ProductCharacteristic,
                                 ProductGalleryItem, ProductMedia, SharedProductGalleryItem)

        for model in (Brand, Group, Product):
            for name, event in (("save", post_save), ("delete", post_delete)):
                event.connect(catalog_changed, sender=model, dispatch_uid=f"catalog-cache-{model.__name__}-{name}")

        for model in (ProductMedia, ProductGalleryItem, SharedProductGalleryItem, ProductCertificate, ProductCharacteristic):
            for event in (post_save, post_delete):
                event.connect(product_content_changed, sender=model)
