import hashlib
import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from shop.models import Product


class Command(BaseCommand):
    help = "Preview reviewed catalogue copy. Back up the DB before running with --apply."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    @transaction.atomic
    def handle(self, *args, **options):
        rows = json.loads((settings.BASE_DIR / "ops/catalog_leads.json").read_text(encoding="utf-8"))
        count = 0
        for row in rows:
            # Lock only the product, not the nullable outer join to the brand.
            product = Product.objects.visible().select_for_update(of=("self",)).filter(slug=row["slug"]).first()
            if not product:
                raise CommandError(f"Unknown or hidden: {row['slug']}")
            prefix = row["lead"] + "\n\n"
            original = product.description or ""
            if original.startswith(prefix):
                continue
            if hashlib.sha256(original.encode()).hexdigest() != row["source"]:
                raise CommandError(f"Review edited description: {product.slug}")
            product.description = prefix + original
            fields = ["description"]
            if heading := row.get("heading"):
                for key, value in (("seo_h1", heading), ("seo_title", f"{heading} | Новатех")):
                    if not (getattr(product, key) or "").strip():
                        setattr(product, key, value)
                        fields.append(key)
            if options["apply"]:
                product.save(update_fields=fields)
            count += 1
        self.stdout.write(f"apply={options['apply']}, products={count}")
