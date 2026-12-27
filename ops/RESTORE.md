# Recovering a single-host deployment

On the recovery host install the two ops/novateh-backup.* units into
/etc/systemd/system/, reload systemd, start novateh-backup.service once
and enable --now novateh-backup.timer. Inspect journalctl -u novateh-backup.
The last seven successful UTC-named snapshots in /var/backups/novateh
contain a checked shop.dump and media/ (unchanged files hard-linked between
backups). Never edit a snapshot in place. Copy media back with its owner and
permissions, not hard links. Monitor free space and failed units. This local
rollback mechanism cannot protect against loss of the server or disk.
Keep an independent encrypted off-host copy and test restores regularly.

Keep the database dump, media archive, and production environment file in
separate encrypted backups. A database dump contains file references, not the
files in the media volume. Do not publish a dump, import workbook, or report
in the media directory.

1. Restore the selected dump into a new database with a dedicated owner. Check
   the checksum, migration state, row counts, and the backup timestamp before
   switching traffic. A restore does not include later orders or catalog edits.
2. Check out the intended backend and frontend Git revisions. Keep real secrets
   only on the host. In addition to the regular backend settings, set
   `ADMIN_URL_PATH` and `BRIDGE_IP` (Docker host gateway).
3. Build the Angular SSR revision on a build machine (`npm ci && npm run build`).
   Transfer the verified contents of `dist/` into a private staging directory;
   build the small runtime image on the host with
   `docker build -f docker/ssr/Dockerfile.runtime -t novateh-ssr:local /path/to/dist`.
   Do not run the Angular compiler on a small production host. Build the backend
   image with `docker build -t novateh-backend:local .`.
4. If the host filters incoming traffic, permit TCP 8300 only on the internal
   Docker bridge to its gateway (for UFW: `ufw allow in on docker0 to "$BRIDGE_IP" port 8300 proto tcp`).
   Do not expose 8300 on the public interface.
   Start the services with `docker compose -f compose.recovery.yml up -d --no-build`.
   Verify `/v1/healthz/`, the home page, a product, admin lists, and representative
   image/document URLs via the loopback-only ingress at `http://127.0.0.1:8300`.
5. Update DNS only after reviewing results. Check both domain names and valid TLS
   from outside. Confirm the old admin path is unavailable and private DB, cache
   and application ports are not exposed.

If the media archive is missing, use `recover_catalog_files.py --help` on a trusted
workstation with Python, pg_restore, requests and openpyxl. Supply the exact brand
names and original workbooks, an explicit HTTPS host allowlist, and a private work
directory. `catalog_source_index.py` can also build a candidate manifest from
public product pages (requires beautifulsoup4). Only transfer `recovered/`
to the media root, without overwriting existing files. Review the private
`report.json` for unresolved records. A unique matching size and file signature
on the correct product are useful evidence, not an archived checksum.
