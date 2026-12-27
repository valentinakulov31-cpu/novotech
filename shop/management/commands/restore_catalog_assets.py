"""Install a reviewed, private archive; never overwrite existing assets."""
import hashlib
import json
import re
import tarfile
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models.functions import Now

from shop.catalog_cache import invalidate_catalog_cache
from shop.models import Product, ProductCertificate, ProductMedia


class Command(BaseCommand):
    help = "Check a trusted restore.tar (restore.json and SHA256-named blobs) before --apply"

    def add_arguments(self, parser):
        parser.add_argument("archive")
        parser.add_argument("--apply", action="store_true")

    def handle(self, archive, apply, **options):
        with tarfile.open(archive, "r:") as bundle, transaction.atomic():
            plan = json.load(bundle.extractfile("restore.json"))
            touched = set()
            installed = set()
            added = 0
            for entry in plan:
                product = Product.objects.visible().select_for_update(of=("self",)).get(
                    pk=entry["id"], sku=entry["sku"])
                role, url, digest = entry["role"], entry["url"], entry["digest"]
                photo = role == "photo"
                if role not in ("photo", "document", "new") or not re.fullmatch(r"[a-f0-9]{64}", digest):
                    raise CommandError("Unexpected archive entry")
                pattern = r"product_media/[a-f0-9]{32}\.webp" if photo else r"product_certificates/[a-f0-9]{32}\.pdf"
                if not re.fullmatch("/static/admin_uploads/" + pattern, url):
                    raise CommandError("Invalid asset path")
                member = bundle.getmember(digest)
                if not member.isfile() or not 0 < member.size == entry["size"] <= 128 * 1024**2:
                    raise CommandError("Invalid asset size")
                data = bundle.extractfile(member).read()
                valid = data[:4] == b"RIFF" and data[8:12] == b"WEBP" if photo else data.startswith(b"%PDF-")
                if not valid or hashlib.sha256(data).hexdigest() != digest:
                    raise CommandError("Asset digest or type mismatch")
                target = Path(settings.MEDIA_ROOT) / url.removeprefix("/static/")
                if not target.resolve().is_relative_to(Path(settings.MEDIA_ROOT).resolve()):
                    raise CommandError("Unexpected storage path")
                model = ProductMedia if photo else ProductCertificate
                exists = model.objects.filter(product=product, url=url, size_bytes=len(data)).exists()
                if role != "new" and not exists:
                    raise CommandError(f"Original record changed: {url}")
                if target.exists():
                    if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
                        raise CommandError(f"Different file already present: {url}")
                elif url not in installed:
                    if apply:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with target.open("xb") as out:
                            out.write(data)
                    installed.add(url)
                    touched.add(product.pk)
                if role == "new" and not exists:
                    if not entry["title"] or model.objects.filter(product=product, url=url).exists():
                        raise CommandError("Conflicting document")
                    if apply:
                        ProductCertificate.objects.create(
                            product=product, url=url, storage_path=str(target), size_bytes=len(data),
                            title=entry["title"], mime_type="application/pdf",
                        )
                    touched.add(product.pk)
                    added += 1
            if apply and touched:
                Product.objects.filter(pk__in=touched).update(content_updated_at=Now())
                invalidate_catalog_cache()
            self.stdout.write(f"apply={apply} files={len(installed)} new_documents={added} products={len(touched)}")
