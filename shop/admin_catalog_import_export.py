from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse, HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import path, reverse

from shop.admin_forms import ProductExportForm, ProductImportForm
from shop.admin_inlines import ProductCertificateInline, ProductGalleryItemInline, ProductMediaInline
from shop.admin_mixins import MediaPreviewAdminMixin, TabbedFieldsetsAdminMixin
from shop.admin_support import SEO_FIELD_NAMES
from shop.admin_yandex import YandexAdminMixin
from shop.model_utils import transliterate_slug
from shop.models import Product
from shop.services import catalog_export as catalog_export_service
from shop.services import catalog_import_jobs as catalog_import_jobs_service
from shop.services import media_assets as media_assets_service


class ProductAdminImportExportMixin(YandexAdminMixin, TabbedFieldsetsAdminMixin, MediaPreviewAdminMixin, admin.ModelAdmin):
    change_list_template = "admin/shop/product/change_list.html"
    inlines = [ProductMediaInline, ProductGalleryItemInline, ProductCertificateInline]
    list_display = ("id", "name", "sku", "rating", "view_count", "brand", "group", "shared_gallery", "price", "available", "is_hidden", "media_preview")
    list_editable = ("rating",)
    search_fields = ("name", "sku", "slug", "search_tsv", "seo_title", "seo_h1")
    autocomplete_fields = ("brand", "group", "shared_gallery")
    list_filter = ("available", "is_hidden", "brand", "group", "shared_gallery")
    readonly_fields = ("media_preview", "yandex_status")
    fieldsets = (
        (
            "Основное",
            {
                "classes": ("tabbed-fieldset",),
                "fields": (
                    "sku",
                    "rating",
                    "slug",
                    "name",
                    "price",
                    "currency",
                    "description",
                    "assortment_html",
                    "characteristics_html",
                    "group",
                    "brand",
                    "shared_gallery",
                    "media_preview",
                    "available",
                    "is_hidden",
                    "search_tsv",
                ),
            },
        ),
        (
            "SEO",
            {
                "classes": ("tabbed-fieldset",),
                "fields": ("yandex_status", *SEO_FIELD_NAMES),
            },
        ),
    )

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path("import-xlsx/", self.admin_site.admin_view(self.import_xlsx_view), name="shop_product_import_xlsx"),
            path("export-xlsx/", self.admin_site.admin_view(self.export_xlsx_view), name="shop_product_export_xlsx"),
        ]
        return custom_urls + urls

    def import_xlsx_view(self, request):
        if not self.has_add_permission(request):
            raise PermissionDenied("У вас нет прав на импорт товаров.")

        form = ProductImportForm(request.POST or None, request.FILES or None)
        if request.method == "POST" and form.is_valid():
            try:
                job = catalog_import_jobs_service.create_catalog_import_job(
                    form.cleaned_data["xlsx_file"],
                    created_by=request.user,
                )
            except Exception as exc:  # noqa: BLE001
                form.add_error("xlsx_file", exc)
            else:
                self.message_user(
                    request,
                    f"Импорт поставлен в очередь. Откройте задание #{job.pk}, чтобы следить за прогрессом.",
                    level=messages.SUCCESS,
                )
                return HttpResponseRedirect(reverse("admin:shop_catalogimportjob_change", args=[job.pk]))

        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": "Импорт товаров из XLSX",
            "form": form,
            "subtitle": (
                "Загрузите XLSX, а импорт выполнится в фоне через Redis. "
                "После постановки в очередь откроется страница задания со статусом и отчётом."
            ),
            "jobs_url": reverse("admin:shop_catalogimportjob_changelist"),
        }
        return TemplateResponse(request, "admin/shop/product/import_xlsx.html", context)

    def export_xlsx_view(self, request):
        if not self.has_view_or_change_permission(request):
            raise PermissionDenied("У вас нет прав на экспорт товаров.")

        form = ProductExportForm(request.POST or None)
        if request.method == "POST" and form.is_valid():
            mode = form.cleaned_data["mode"]
            selected_group = form.cleaned_data.get("group")
            if mode == ProductExportForm.MODE_SINGLE_GROUP:
                return self._export_single_group_workbook(selected_group)
            if mode == ProductExportForm.MODE_ALL_PRODUCTS:
                return self._export_all_products_workbook()
            return self._export_grouped_zip()

        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": "Экспорт товаров в XLSX",
            "form": form,
            "subtitle": (
                "Можно выгрузить одну категорию, все категории архивом или весь каталог одним Excel-файлом. "
                "Каждый XLSX содержит отдельные листы со всеми фото, галереями, сертификатами, "
                "характеристиками, группами и брендами."
            ),
            "submit_label": "Экспортировать",
        }
        return TemplateResponse(request, "admin/shop/product/export_xlsx.html", context)

    def _export_single_group_workbook(self, group):
        payload = catalog_export_service.workbook_bytes_from_product_export(
            Product.objects.filter(group=group).order_by("name", "id"),
            title=group.slug or group.name,
        )
        filename = f"products_{transliterate_slug(group.slug or group.name)}.xlsx"
        response = HttpResponse(
            payload,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response

    def _export_grouped_zip(self):
        from shop.models import Group

        buffer = BytesIO()
        with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
            groups = Group.objects.order_by("name")
            for group in groups:
                products = Product.objects.filter(group=group).order_by("name", "id")
                if not products.exists():
                    continue
                archive.writestr(
                    f"products_{transliterate_slug(group.slug or group.name)}.xlsx",
                    catalog_export_service.workbook_bytes_from_product_export(
                        products,
                        title=group.slug or group.name,
                    ),
                )

            products_without_group = Product.objects.filter(group__isnull=True).order_by("name", "id")
            if products_without_group.exists():
                archive.writestr(
                    "products_without_group.xlsx",
                    catalog_export_service.workbook_bytes_from_product_export(
                        products_without_group,
                        title="Без категории",
                    ),
                )

        buffer.seek(0)
        response = HttpResponse(buffer.getvalue(), content_type="application/zip")
        response["Content-Disposition"] = 'attachment; filename="products_by_groups.zip"'
        return response

    def _export_all_products_workbook(self):
        payload = catalog_export_service.workbook_bytes_from_product_export(
            Product.objects.order_by("group__name", "name", "id"),
            title="Все товары",
        )
        response = HttpResponse(
            payload,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = 'attachment; filename="all_products.xlsx"'
        return response

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        media_assets_service.ensure_single_primary(form.instance)
        media_assets_service.sync_product_media(form.instance)
