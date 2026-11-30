"""Build a recovery manifest from public supplier sitemaps and exact catalog identities."""
import argparse
import json
import re
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

import requests
from bs4 import BeautifulSoup

from recover_catalog_files import allowed, records

SOURCES = (
    ("Acoustic Group", "www.acoustic.ru", "/productions/"),
    ("K-FLEX", "k-flex-st.ru", "/catalog/"),
)
AGENT = "Novateh media recovery/1.0"


def norm(v):
    return "".join(c for c in v.casefold() if c.isalnum())


def get(url):
    response = requests.get(url, headers={"User-Agent": AGENT}, timeout=(6, 15), allow_redirects=False)
    if response.status_code != 200:
        raise ValueError(f"HTTP {response.status_code}: {url}")
    return response.content


def crawl(brand, host, prefix, products):
    root = "https://" + host
    robots = RobotFileParser()
    robots.parse(get(root + "/robots.txt").decode("utf8", "replace").splitlines())
    urls = defaultdict(set)
    def sitemap(url, depth):
        if not allowed(url, {host}) or depth > 1:
            return
        doc = ElementTree.fromstring(get(url))
        for loc in doc.findall(".//{*}loc"):
            href = (loc.text or "").strip()
            if not allowed(href, {host}):
                continue
            if doc.tag.endswith("sitemapindex"):
                sitemap(href, depth + 1)
            else:
                path = urlsplit(href).path
                if path.startswith(prefix) and robots.can_fetch(AGENT, href):
                    urls[norm(path.rstrip("/").rsplit("/", 1)[-1])].add(href)
    sitemap(root + "/sitemap.xml", 0)
    def item(product):
        keys = {norm(product[f]) for f in ("sku", "slug")}
        # Only inspect unique paths corresponding to the catalog SKU/slug.
        matches = set().union(*(urls[k] for k in keys))
        if len(matches) != 1:
            return None
        page = next(iter(matches))
        time.sleep(.25)
        try:
            soup = BeautifulSoup(get(page), "html.parser")
        except (ValueError, OSError):
            return None
        title = soup.find("h1")
        if not title:
            return None
        heading = norm(title.get_text(" ", strip=True))
        if len(heading) < 3 or not (heading == norm(product["name"]) or
                                    (brand == "Acoustic Group" and norm(product["name"]).startswith(heading))):
            return None
        images = set()
        for tag in soup.select('img[itemprop="image"][src],meta[property="og:image"][content]'):
            url = urljoin(page, tag.get("src") or tag["content"])
            if allowed(url, {host}) and robots.can_fetch(AGENT, url):
                images.add(url)
        return product["id"], {"media_urls": sorted(images)}
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(pair for pair in pool.map(item, products) if pair)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dump", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    brands = {r["id"]: r["name"] for r in records(args.dump, "brands")}
    products = list(records(args.dump, "products"))
    data = {}
    for brand, host, prefix in SOURCES:
        try:
            found = crawl(brand, host, prefix, [p for p in products if brands[p["brand_id"]] == brand])
            print(brand, len(found), flush=True)
            data.update(found)
        except (ValueError, OSError, ElementTree.ParseError) as err:
            print(brand, type(err).__name__, flush=True)
    args.output.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")


if __name__ == "__main__":
    main()

