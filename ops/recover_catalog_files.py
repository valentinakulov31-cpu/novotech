"""Recover missing media from a pg_dump and supplier manifests, without database writes.

Run on a trusted recovery workstation. Output contains public files only; keep the
report/cache outside the served directory. Requires pg_restore, requests, openpyxl.
"""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import openpyxl
import requests


ROLES = {
    "product_media": "media_urls",
    "product_gallery_items": "gallery_urls",
    "product_certificates": "certificate_urls",
}
SAFE_PATH = re.compile(r"/static/(admin_uploads/[a-z_]+/[a-fA-F0-9]{32}\.([a-zA-Z0-9]+))")
MAX_BYTES = 128 * 1024 * 1024


def records(dump, table):
    data = subprocess.check_output(["pg_restore", "--data-only", "-f", "-", "-t", table, str(dump)])
    fields = None
    for line in data.decode("utf8").split("\n"):
        line = line.rstrip("\r")
        if line.startswith("COPY "):
            fields = line.split("(", 1)[1].split(")", 1)[0].split(", ")
        elif fields and line == r"\.":
            return
        elif fields:
            yield dict(zip(fields, line.split("\t"), strict=True))


def allowed(url, hosts):
    parsed = urlsplit(url)
    return (parsed.scheme == "https" and parsed.hostname in hosts and
            not parsed.username and not parsed.password and parsed.port in (None, 443))


def fetch(url, cache, hosts):
    key = hashlib.sha256(url.encode()).hexdigest()
    target = cache / key
    if target.is_file():
        return target
    for _ in range(4):
        if not allowed(url, hosts):
            raise ValueError("unapproved source")
        with requests.get(url, timeout=(7, 20), allow_redirects=False, stream=True,
                          headers={"User-Agent": "Novateh media recovery/1.0"}) as response:
            if response.is_redirect:
                url = urljoin(url, response.headers["Location"])
                continue
            response.raise_for_status()
            if int(response.headers.get("Content-Length") or 0) > MAX_BYTES:
                raise ValueError("oversize")
            tmp = target.with_suffix(".part")
            try:
                with tmp.open("wb") as out:
                    for chunk in response.iter_content(65536):
                        if out.tell() + len(chunk) > MAX_BYTES:
                            raise ValueError("oversize")
                        out.write(chunk)
                tmp.replace(target)
            finally:
                tmp.unlink(missing_ok=True)
            return target
    raise ValueError("redirect loop")


def signature(path):
    with path.open("rb") as f:
        h = f.read(16)
    if h.startswith(b"\xff\xd8\xff"):
        return {"jpg", "jpeg"}
    if h.startswith(b"\x89PNG\r\n\x1a\n"):
        return {"png"}
    if h.startswith(b"%PDF-"):
        return {"pdf"}
    if h[:4] == b"RIFF" and h[8:12] == b"WEBP":
        return {"webp"}
    if h[4:8] == b"ftyp":
        return {"mp4", "m4v"} if h[8:12] not in (b"avif", b"avis") else {"avif"}
    if h[:6] in (b"GIF89a", b"GIF87a"):
        return {"gif"}
    return set()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dump", required=True, type=Path)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--manifest", nargs=2, action="append", default=[], metavar=("BRAND", "XLSX"))
    parser.add_argument("--host", action="append", default=[])
    parser.add_argument("--catalog-json", type=Path, help="optional {product_id: {media_urls: [urls], ...}}")
    parser.add_argument("--local-media", action="append", default=[], type=Path)
    args = parser.parse_args()
    cache = args.work / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    dest = args.work / "recovered"
    brands = {b["id"]: b["name"] for b in records(args.dump, "brands")}
    products = {p["id"]: p for p in records(args.dump, "products")}
    index = defaultdict(set)
    for p in products.values():
        for field in ("sku", "slug", "name"):
            index[brands[p["brand_id"]], field, p[field].strip().casefold()].add(p["id"])
    candidates = defaultdict(set)
    if args.catalog_json:
        for pid, roles in json.loads(args.catalog_json.read_text("utf8")).items():
            for role, links in roles.items():
                if pid in products and role in ROLES.values():
                    candidates[pid, role].update(links)
    for brand, xlsx in args.manifest:
        book = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
        try:
            values = iter(book["Products"].values)
            fields = next(values)
            for values_row in values:
                row = dict(zip(fields, values_row))
                ids = set().union(*(index[brand, f, str(row.get(f) or "").strip().casefold()]
                                    for f in ("sku", "slug", "name") if row.get(f)))
                if len(ids) == 1:
                    for field in ROLES.values():
                        urls = re.findall(r"https?://.*?(?=(?:[,;|\s]+https?://)|[\r\n]|$)",
                                          str(row.get(field) or ""))
                        candidates[next(iter(ids)), field].update(u.strip() for u in urls)
        finally:
            book.close()
    hosts = set(args.host)
    urls = sorted({url for pool in candidates.values() for url in pool if allowed(url, hosts)})
    def download(url):
        try:
            return url, fetch(url, cache, hosts), None
        except (OSError, ValueError) as exc:
            return url, None, type(exc).__name__
    with ThreadPoolExecutor(max_workers=4) as pool:
        fetched = list(pool.map(download, urls))
    files = {u: p for u, p, _ in fetched if p}
    counts = Counter()
    unresolved = []
    for table, role in ROLES.items():
        for row in records(args.dump, table):
            match = SAFE_PATH.fullmatch(row["url"])
            if not match:
                continue
            rel, ext = match.groups()
            size = int(row["size_bytes"])
            pid = row["product_id"]
            target = dest / rel
            pool = [root / rel for root in args.local_media]
            pool += [files[u] for u in candidates[pid, role] if u in files]
            valid = {path for path in pool if path.is_file() and path.stat().st_size == size
                     and ext.lower() in signature(path)}
            key = brands[products[pid]["brand_id"]] + "/" + role
            if target.exists() and target.stat().st_size == size and ext.lower() in signature(target):
                counts[key + "/present"] += 1
            elif valid and len({hashlib.sha256(p.read_bytes()).digest() for p in valid}) == 1:
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    raise ValueError("conflicting recovered file " + rel)
                tmp = target.with_suffix(".partial")
                shutil.copyfile(next(iter(valid)), tmp)
                tmp.replace(target)
                counts[key + "/recovered"] += 1
            else:
                counts[key + "/missing"] += 1
                unresolved.append({"file": rel, "product_id": pid, "role": role})
    result = {"counts": dict(counts), "source_urls": len(urls), "downloaded": len(files),
              "errors": dict(Counter(error for _, _, error in fetched if error)),
              "missing": unresolved}
    (args.work / "report.json").write_text(json.dumps(result, ensure_ascii=False), "utf8")
    print(json.dumps({k: v for k, v in result.items() if k != "missing"}, ensure_ascii=False))


if __name__ == "__main__":
    main()

