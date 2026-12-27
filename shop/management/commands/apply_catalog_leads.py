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
        parser.add_argument("--descriptions", action="store_true", help="Reviewed short-description replacements")

    @transaction.atomic
    def handle(self, *args, **options):
        name = "catalog_descriptions.json" if options["descriptions"] else "catalog_leads.json"
        rows = json.loads((settings.BASE_DIR / "ops" / name).read_text(encoding="utf-8"))
        count = 0
        for row in rows:
            # Lock only the product, not the nullable outer join to the brand.
            product = Product.objects.visible().select_for_update(of=("self",)).filter(slug=row["slug"]).first()
            if not product:
                raise CommandError(f"Unknown or hidden: {row['slug']}")
            original = product.description or ""
            if options["descriptions"]:
                replacement = row["description"]
                if original == replacement:
                    continue
            else:
                prefix = row["lead"] + "\n\n"
                if original.startswith(prefix):
                    continue
                replacement = prefix + original
            if hashlib.sha256(original.encode()).hexdigest() != row["source"]:
                raise CommandError(f"Review edited description: {product.slug}")
            product.description = replacement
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
