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

## Recovery checklist

For the second editorial batch use apply_catalog_leads --descriptions with
the same preview, backup and --apply procedure. A replacement is only applied
to the reviewed source hash; the original description is retained in backup.

The public contacts page supports the literal placeholder `{schedule}` in the
second company HTML block. Edit the working hours in the published ContactInfo
entry; the footer and the placeholder then display the same escaped text.
Use the placeholder on its own outside a paragraph.

Storefront presenters and the IndexNow worker must share the same media volume.
Missing local uploads remain in the database, admin and exports. After a restore
allow up to one minute for cached API responses and ten for reconciliation.
The restore_catalog_assets management command is for operator-reviewed archives
only; run without --apply first. It verifies checksums, SKU, role and original
record sizes; new documents require individual review, not just a filename match.

## Product search report

For manual queue updates use a separate normalized UTF-8 CSV with headers
url,added,state and ISO 8601 timestamps with zone. This merges observed tasks,
not requests to send. A DONE row is not a search result. Only load new reports,
not archived snapshots; when reports disagree, the most recently loaded wins.

Open Products > Индексация Яндекса, or the SEO tab on a product. All times
are Krasnoyarsk local time. Reports are read without external requests. The
IndexNow delivery table is independent of Webmaster's recrawl queue and
neither indicates that the URL is in search. Unknown means no exact URL in
the current snapshots, not an exclusion. The search result can be older
than a successful recrawl. Counters scope to visibility and text search.

Superusers can upload full, unfiltered UTF-8 CSVs from Webmaster > Страницы
в поиске > Все страницы / Исключённые страницы. One file replaces one
snapshot; do not upload filtered exports. There is no request to recrawl.

Optional automatic refresh requires owner's read-only Webmaster OAuth access.
Place the raw token in a root-only file at /var/lib/novateh/webmaster/token
outside the repository and outside the public IndexNow proof directory.
Never put credentials into the exported CSV, admin form or web container.
After migrating and tagging the new backend image, validate once and enable:

```sh
docker compose -f compose.recovery.yml --profile webmaster run --rm --no-deps webmaster_worker python manage.py sync_webmaster
docker compose -f compose.recovery.yml --profile webmaster up -d --no-deps webmaster_worker
docker compose -f compose.recovery.yml --profile webmaster logs --tail=20 webmaster_worker
```

The worker reads only /user, /search-urls/in-search/samples and /recrawl/queue
every six hours. The excluded-URLs list remains a separately dated CSV.
Failed syncs keep previous snapshots and retry hourly. Renew the token on 401.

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
