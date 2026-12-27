from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import HttpResponseRedirect
from django.template.loader import render_to_string
from django.template.response import TemplateResponse
from django.urls import path, reverse

from shop.services.yandex_reports import EXCLUDED, RECRAWL, SEARCH, read_csv_report, store_reports
from shop.services.yandex_status import DELIVERY_LABELS, SEARCH_LABELS, report_rows


class ReportUpload(forms.Form):
    search = forms.FileField(label="Все страницы", required=False)
    excluded = forms.FileField(label="Исключённые страницы", required=False)
    recrawl = forms.FileField(
        label="Заявки переобхода", required=False,
        help_text="Отдельный CSV: url,added,state. Время в ISO 8601 с часовым поясом. "
                  "Статусы: SUBMITTED, IN_PROGRESS, DONE, FAILED. История дополняется.",
    )

    def clean(self):
        data = super().clean()
        self.reports = {}
        for kind in (SEARCH, EXCLUDED, RECRAWL):
            if data.get(kind):
                try:
                    self.reports[kind] = read_csv_report(data[kind], kind)
                except ValueError:
                    self.add_error(kind, "Проверьте CSV: нужен полный отчёт для https://nvt24.ru из указанной вкладки.")
        if not self.errors and not self.reports:
            raise forms.ValidationError("Выберите хотя бы один CSV.")
        return data


class YandexAdminMixin:
    def get_urls(self):
        return [
            path("yandex/", self.admin_site.admin_view(self.yandex_view), name="shop_product_yandex"),
        ] + super().get_urls()

    @admin.display(description="Яндекс")
    def yandex_status(self, obj):
        if not obj or not obj.pk:
            return "Статус появится после публикации."
        rows, _ = report_rows(self.model.objects.filter(pk=obj.pk))
        if not rows:
            return "Нет данных"
        return render_to_string("admin/shop/product/yandex_summary.html", {"row": rows[0]})

    def yandex_view(self, request):
        if not self.has_view_or_change_permission(request):
            raise PermissionDenied
        form = ReportUpload()
        if request.method == "POST":
            if not request.user.is_superuser:
                raise PermissionDenied
            form = ReportUpload(request.POST, request.FILES)
            if form.is_valid():
                store_reports(form.reports, "CSV")
                self.message_user(request, "Отчёты Яндекса обновлены.", messages.SUCCESS)
                return HttpResponseRedirect(reverse("admin:shop_product_yandex"))

        query = request.GET.get("q", "").strip()[:255]
        visibility = request.GET.get("visibility", "public")
        search = request.GET.get("search", "")
        delivery = request.GET.get("delivery", "")
        products = self.get_queryset(request).order_by("name", "pk")
        if visibility not in {"all", "hidden"}:
            products = products.visible()
        product_id = request.GET.get("product", "")
        if product_id.isdecimal() and len(product_id) <= 18:
            products = products.filter(pk=int(product_id))
        rows, reports = report_rows(products)
        if visibility == "hidden":
            rows = [r for r in rows if r["hidden"]]
        if query:
            needle = query.casefold()
            rows = [r for r in rows if any(
                needle in v.casefold() for v in (r["product"]["sku"], r["product"]["name"], r["url"])
            )]
        totals = {
            "all": len(rows),
            "sent": sum("sent" in r["delivery"]["flags"] for r in rows),
            **{key: sum(r["search"]["key"] == key for r in rows) for key in SEARCH_LABELS},
        }
        if search in SEARCH_LABELS:
            rows = [r for r in rows if r["search"]["key"] == search]
        if delivery in DELIVERY_LABELS:
            rows = [r for r in rows if delivery in r["delivery"]["flags"]]
        params = request.GET.copy()
        params.pop("page", None)
        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": "Индексация Яндекса",
            "reports": reports, "form": form, "q": query,
            "visibility": visibility, "search": search, "delivery": delivery,
            "search_labels": SEARCH_LABELS, "delivery_labels": DELIVERY_LABELS,
            "totals": totals, "params": params.urlencode(),
            "page": Paginator(rows, 50).get_page(request.GET.get("page")),
        }
        return TemplateResponse(request, "admin/shop/product/yandex.html", context)
