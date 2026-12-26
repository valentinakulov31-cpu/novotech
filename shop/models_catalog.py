from django.conf import settings
from django.core.validators import MaxValueValidator
from django.db import models
from django.db.models.functions import Now
from django.utils import timezone

from shop.catalog_querysets import BrandQuerySet, ProductQuerySet
from shop.model_constants import CHARACTERISTIC_TYPE_CHOICES
from shop.model_utils import (
    assign_sort_order,
    include_update_fields,
    prepare_brand_search_fields,
    prepare_characteristic_search_index,
    prepare_group_search_fields,
    prepare_product_search_index,
    refresh_product_search_index,
    unique_product_slug,
)


class SitemapItem(models.Model):
    # Keep old workers compatible while deploying the additive migration.
    content_updated_at = models.DateTimeField(auto_now=True, db_default=Now())

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        include_update_fields(kwargs, "content_updated_at")
        super().save(*args, **kwargs)


class Brand(SitemapItem):
    """Product brands."""

    name = models.CharField(max_length=255)
    slug = models.CharField(max_length=255, unique=True, blank=True, null=True)
    search_synonyms = models.JSONField(default=list, blank=True)
    search_index = models.TextField(default="", blank=True)
    media = models.CharField(max_length=1024, null=True, blank=True)
    is_hidden = models.BooleanField(
        "Скрыт на сайте", default=False,
        help_text="Скрывает бренд и его товары из каталога, поиска и карты сайта.",
    )

    objects = BrandQuerySet.as_manager()

    class Meta:
        db_table = "brands"
        verbose_name = "Бренд"
        verbose_name_plural = "Бренды"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.search_synonyms, self.search_index = prepare_brand_search_fields(self)
        include_update_fields(kwargs, "search_synonyms", "search_index")
        super().save(*args, **kwargs)


class City(models.Model):
    """SEO city dictionary for geo pages."""

    name = models.CharField(max_length=255)
    slug = models.CharField(max_length=255, unique=True)
    name_in_prepositional = models.CharField(max_length=255, blank=True, null=True)
    sort_order = models.IntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "cities"
        ordering = ["sort_order", "name", "id"]
        verbose_name = "Город"
        verbose_name_plural = "Города"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        assign_sort_order(self)
        super().save(*args, **kwargs)


class RankedItem(SitemapItem):
    rating = models.PositiveSmallIntegerField(
        "Приоритет", default=0, db_default=0, validators=[MaxValueValidator(100)],
        help_text="От 0 до 100. Выше приоритет, затем больше просмотров. 0 — обычный показ.",
    )

    class Meta:
        abstract = True


class Group(RankedItem):
    """Product groups/categories."""

    parent = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="children",
    )
    name = models.CharField(max_length=255)
    sort_order = models.IntegerField("Порядок групп у бренда", default=0, help_text="Меньше число — выше группа. Для аксессуаров удобно использовать 1000.")
    slug = models.CharField(max_length=255, unique=True)
    search_synonyms = models.JSONField(default=list, blank=True)
    search_index = models.TextField(default="", blank=True)
    description = models.TextField(null=True, blank=True)
    media = models.CharField(max_length=1024, null=True, blank=True)
    seo_title = models.CharField(max_length=255, null=True, blank=True)
    seo_h1 = models.CharField(max_length=255, null=True, blank=True)
    seo_description = models.TextField(null=True, blank=True)
    seo_keywords = models.TextField(null=True, blank=True)
    seo_canonical_url = models.CharField(max_length=1024, null=True, blank=True)
    seo_robots = models.CharField(max_length=255, null=True, blank=True)

    class Meta:
        db_table = "groups"
        verbose_name = "Группа товаров"
        verbose_name_plural = "Группы товаров"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.search_synonyms, self.search_index = prepare_group_search_fields(self)
        include_update_fields(kwargs, "search_synonyms", "search_index")
        super().save(*args, **kwargs)


class SharedProductGallery(models.Model):
    """Shared gallery that can be attached to many products."""

    name = models.CharField(max_length=255)
    slug = models.CharField(max_length=255, unique=True)
    description = models.TextField(blank=True, null=True)

    class Meta:
        db_table = "shared_product_galleries"
        ordering = ["name", "id"]
        verbose_name = "Общая галерея"
        verbose_name_plural = "Общие галереи"

    def __str__(self):
        return self.name


class Product(RankedItem):
    """Catalog products."""

    sku = models.CharField(max_length=255, unique=True)
    slug = models.CharField(max_length=255, unique=True, blank=True)
    name = models.CharField(max_length=255)
    price = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=10)
    description = models.TextField(null=True, blank=True)
    assortment_html = models.TextField(null=True, blank=True)
    characteristics_html = models.TextField(null=True, blank=True)
    group = models.ForeignKey(Group, on_delete=models.SET_NULL, null=True, blank=True, related_name="products")
    brand = models.ForeignKey(Brand, on_delete=models.SET_NULL, null=True, blank=True, related_name="products")
    shared_gallery = models.ForeignKey(
        SharedProductGallery,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="products",
    )
    media = models.JSONField(null=True, blank=True)
    available = models.BooleanField(default=True)
    is_hidden = models.BooleanField("Скрыт на сайте", default=False)
    search_tsv = models.TextField("Search synonyms", null=True, blank=True)
    search_index = models.TextField(default="", blank=True)
    seo_title = models.CharField(max_length=255, null=True, blank=True)
    seo_h1 = models.CharField(max_length=255, null=True, blank=True)
    seo_description = models.TextField(null=True, blank=True)
    seo_keywords = models.TextField(null=True, blank=True)
    seo_canonical_url = models.CharField(max_length=1024, null=True, blank=True)
    seo_robots = models.CharField(max_length=255, null=True, blank=True)

    objects = ProductQuerySet.as_manager()

    class Meta:
        db_table = "products"
        verbose_name = "Товар"
        verbose_name_plural = "Товары"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_product_slug(self, self.name or self.sku)
        else:
            self.slug = unique_product_slug(self, self.slug)
        self.search_index = prepare_product_search_index(self)
        include_update_fields(kwargs, "slug", "search_index")
        super().save(*args, **kwargs)


class ProductViews(models.Model):
    product = models.OneToOneField(Product, on_delete=models.CASCADE, primary_key=True, related_name="stats")
    count = models.PositiveBigIntegerField(default=0)


class GroupViews(models.Model):
    group = models.OneToOneField(Group, on_delete=models.CASCADE, primary_key=True, related_name="stats")
    count = models.PositiveBigIntegerField(default=0)


class ProductMedia(models.Model):
    """Product preview media."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="media_files")
    storage_path = models.CharField(max_length=1024)
    url = models.CharField(max_length=1024)
    mime_type = models.CharField(max_length=255)
    media_kind = models.CharField(max_length=50, default="image")
    size_bytes = models.IntegerField()
    variants = models.JSONField(null=True, blank=True)
    is_primary = models.BooleanField(default=False)
    sort_order = models.IntegerField(default=0)
    alt_text = models.CharField(max_length=255, null=True, blank=True)

    class Meta:
        db_table = "product_media"
        ordering = ["-is_primary", "sort_order", "id"]

    def __str__(self):
        return f"Media for {self.product.name}"

    def save(self, *args, **kwargs):
        assign_sort_order(self, filters={"product": self.product})
        super().save(*args, **kwargs)


class MediaLibrary(ProductMedia):
    class Meta:
        proxy = True
        verbose_name = "Библиотека медиа"
        verbose_name_plural = "Библиотека медиа"


class SharedProductGalleryItem(models.Model):
    """Gallery item that belongs to a shared gallery."""

    gallery = models.ForeignKey(SharedProductGallery, on_delete=models.CASCADE, related_name="items")
    storage_path = models.CharField(max_length=1024)
    url = models.CharField(max_length=1024)
    mime_type = models.CharField(max_length=255)
    file_kind = models.CharField(max_length=50, default="image")
    size_bytes = models.IntegerField()
    sort_order = models.IntegerField(default=0)
    title = models.CharField(max_length=255, null=True, blank=True)

    class Meta:
        db_table = "shared_product_gallery_items"
        ordering = ["sort_order", "id"]
        verbose_name = "Элемент общей галереи"
        verbose_name_plural = "Элементы общей галереи"

    def __str__(self):
        return f"{self.title or self.gallery.name} ({self.gallery.name})"

    def save(self, *args, **kwargs):
        assign_sort_order(self, filters={"gallery": self.gallery})
        super().save(*args, **kwargs)


class ProductGalleryItem(models.Model):
    """Full gallery files for product pages."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="gallery_items")
    storage_path = models.CharField(max_length=1024)
    url = models.CharField(max_length=1024)
    mime_type = models.CharField(max_length=255)
    file_kind = models.CharField(max_length=50, default="image")
    size_bytes = models.IntegerField()
    sort_order = models.IntegerField(default=0)
    title = models.CharField(max_length=255, null=True, blank=True)

    class Meta:
        db_table = "product_gallery_items"
        ordering = ["sort_order", "id"]
        verbose_name = "Элемент галереи товара"
        verbose_name_plural = "Галерея товаров"

    def __str__(self):
        return f"Gallery item for {self.product.name}"

    def save(self, *args, **kwargs):
        assign_sort_order(self, filters={"product": self.product})
        super().save(*args, **kwargs)


class ProductCertificate(models.Model):
    """Certificates attached to a product."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="certificates")
    title = models.CharField(max_length=255)
    storage_path = models.CharField(max_length=1024)
    url = models.CharField(max_length=1024)
    mime_type = models.CharField(max_length=255)
    size_bytes = models.IntegerField()
    sort_order = models.IntegerField(default=0)

    class Meta:
        db_table = "product_certificates"
        ordering = ["sort_order", "id"]
        verbose_name = "Сертификат товара"
        verbose_name_plural = "Сертификаты товаров"

    def __str__(self):
        return f"{self.title} for {self.product.name}"

    def save(self, *args, **kwargs):
        assign_sort_order(self, filters={"product": self.product})
        super().save(*args, **kwargs)


class CatalogImportJob(models.Model):
    """Background catalog import task."""

    STATUS_QUEUED = "queued"
    STATUS_PROCESSING = "processing"
    STATUS_SUCCEEDED = "succeeded"
    STATUS_FAILED = "failed"
    STATUS_CHOICES = (
        (STATUS_QUEUED, "В очереди"),
        (STATUS_PROCESSING, "Обрабатывается"),
        (STATUS_SUCCEEDED, "Завершён"),
        (STATUS_FAILED, "Ошибка"),
    )

    source_file = models.FileField(upload_to="import_jobs/source/%Y/%m/%d")
    original_filename = models.CharField(max_length=255)
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default=STATUS_QUEUED)
    queue_name = models.CharField(max_length=255, default="catalog_import_jobs")
    counters = models.JSONField(default=dict, blank=True)
    issues = models.JSONField(default=list, blank=True)
    fatal_error = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="catalog_import_jobs",
    )
    created_at = models.DateTimeField(default=timezone.now)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "catalog_import_jobs"
        ordering = ["-created_at", "-id"]
        verbose_name = "Импорт каталога"
        verbose_name_plural = "Импорт каталога"

    def __str__(self):
        return f"Импорт #{self.pk} ({self.original_filename})"

    @property
    def is_finished(self) -> bool:
        return self.status in {self.STATUS_SUCCEEDED, self.STATUS_FAILED}


class Characteristic(models.Model):
    """Characteristic definitions (EAV)."""

    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="characteristics")
    name = models.CharField(max_length=255)
    slug = models.CharField(max_length=255, default="")
    data_type = models.CharField(max_length=50, choices=CHARACTERISTIC_TYPE_CHOICES, default="text")
    unit = models.CharField(max_length=50, null=True, blank=True)
    search_index = models.TextField(default="", blank=True)
    is_filterable = models.BooleanField(default=True)
    is_searchable = models.BooleanField(default=False)

    class Meta:
        db_table = "characteristics"
        verbose_name = "Характеристика"
        verbose_name_plural = "Характеристики"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.search_index = prepare_characteristic_search_index(self)
        include_update_fields(kwargs, "search_index")
        super().save(*args, **kwargs)


class ProductCharacteristic(models.Model):
    """Characteristic values for products (EAV)."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="characteristics")
    characteristic = models.ForeignKey(Characteristic, on_delete=models.CASCADE)
    value = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "product_characteristics"
        verbose_name = "Значение характеристики товара"
        verbose_name_plural = "Значения характеристик товаров"

    def __str__(self):
        return f"{self.product.name} - {self.characteristic.name}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.product_id:
            refresh_product_search_index(self.product)

    def delete(self, *args, **kwargs):
        product = self.product
        result = super().delete(*args, **kwargs)
        refresh_product_search_index(product)
        return result
