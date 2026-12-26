# Catalog SEO

Public routes are `/product/<slug>`, `/group/<slug>` and `/brand/<slug>`.
The catalog root remains `/catalog`. External canonical URLs are rejected.
Generated titles and descriptions identify Novateh; supplier descriptions are
preserved as product content and are not reused for marketing metadata.
Keep SEO override columns empty when importing supplier data. Custom overrides
are still supported for deliberately written, site-specific metadata.

## Indexing checks

The recovery stack serves the public IndexNow proof at the root of the
canonical site. On a new host run `python3 ops/init_indexnow.py` once before
starting ingress. Only proof files go in that directory. Verify the file's
contents via HTTPS and notify Yandex only about changed public URLs.

Run `python3 ops/check_indexing.py` from outside the host for an SSR,
canonical and sitemap check, or pass one or more newline-separated URL
lists to validate every candidate before submission. The scheduled Actions
check is read-only. Check the workflow's failure notifications in GitHub.

Migration 0041 initializes the catalogue timestamp on the SEO release.
Normal saves and related media update it; page views do not. For bulk SQL
edits explicitly update content_updated_at. Static pages have no trustworthy
edit timestamp and intentionally omit lastmod.

For the December editorial pass only: back up PostgreSQL, run
`python manage.py apply_catalog_leads`, verify the preview, then repeat
with `--apply`. Mismatched source text aborts the transaction. Existing
editorial headings are kept. Do not schedule this one-time edit.

## Product notifications to Yandex

The recovery stack runs a single `indexnow_worker` independently of web and
imports. It reads the same proof directory as Caddy (read-only). On first
installation on an existing catalog, migrate the DB and run the following
before starting the worker to avoid announcing every existing product:

```sh
docker compose -f compose.recovery.yml run --rm --no-deps indexnow_worker python manage.py process_indexnow --baseline
docker compose -f compose.recovery.yml up -d --no-deps indexnow_worker
docker compose -f compose.recovery.yml logs --tail=30 indexnow_worker
```

Do not repeat the baseline on upgrades. The worker checks committed product
revisions every minute and reconciles full content every ten minutes. Only
public self-canonical product URLs are sent, never customer data, hidden
products or deletion notices. Repeated edits coalesce. A request leases its
URLs for ten minutes. HTTP 200 confirms submission, not indexing. Pending key
validation (202) and failures retry with backoff up to six hours. For a
persistent 403, verify that the public proof matches the mounted file.
Use `--once` to process one due batch manually (this is not a dry run).

## Reset imported overrides

Preview (no writes):

```sh
python manage.py reset_catalog_seo
```

After making a database backup, apply with a new, private backup filename:

```sh
python manage.py reset_catalog_seo --apply --backup /private-backups/catalog-seo.json
```

Only `seo_title`, `seo_h1`, `seo_description`, `seo_keywords` and
`seo_canonical_url` on Product and Group are reset. `seo_robots`, visibility,
descriptions, characteristics, prices, photos, certificates and relationships
are unchanged. The command locks selected rows, exclusively creates and fsyncs
the backup before updating, and invalidates the shared catalog cache.
Re-running after cleanup is a no-op. Never put the backup in media/static.

The JSON backup is NOT a Django fixture: do not use `loaddata`. For a targeted
rollback, read `records` and restore only the five names in `fields`, using
Product/Group primary keys and an atomic transaction. Review intervening edits
first, and invalidate the catalog cache afterward. A full database snapshot is
the separate disaster-recovery fallback, not the normal metadata rollback.

## Verification

```sh
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test shop.tests_seo_cleanup shop.tests_seo_infra shop.tests_geo_seo shop.tests_catalog_media shop.tests_catalog_visibility
```

2026-09-07: 40 targeted tests passed; no migration drift. The full `shop.tests`
suite retains its existing four search/facet failures and the undefined
`cleaned_html` variable in `tests_admin_ui`. These are not SEO regressions.

## Yandex products

Technical SEO does not automatically connect a merchant feed. At the audit,
all 287 public products had zero prices (price on request). Do not publish zero
as a free offer, fabricate prices, reviews or ratings. Real prices and compliant
photos are prerequisites for a useful merchant feed; its acceptance must be
verified separately in the Yandex merchant account.
