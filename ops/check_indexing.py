"""External HTTPS/SSR smoke test. Optionally validate an entire submission list."""
import argparse
from html.parser import HTMLParser
from pathlib import Path
from time import sleep
from urllib.request import Request, urlopen
from xml.etree import ElementTree

SITE = "https://nvt24.ru"


def fetch(url, *, xml=False):
    request = Request(url, headers={"User-Agent": "Novateh-Index-Monitor/1.0"})
    with urlopen(request, timeout=15) as result:
        if result.status != 200 or result.geturl() != url:
            raise ValueError(f"{url}: unexpected response {result.status} {result.geturl()}")
        # Django marks the XML document itself noindex, not its listed pages.
        if not xml and "noindex" in result.headers.get("X-Robots-Tag", "").lower():
            raise ValueError(f"{url}: X-Robots-Tag noindex")
        return result.read().decode("utf-8")


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.h1 = 0
        self.canonicals = []
        self.meta = {}

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "h1":
            self.h1 += 1
        if tag == "link" and values.get("rel") == "canonical":
            self.canonicals.append(values.get("href"))
        if tag == "meta":
            self.meta.setdefault(values.get("name"), []).append(values.get("content") or "")


def check(url):
    page = Page()
    page.feed(fetch(url))
    if page.h1 != 1 or page.canonicals != [url]:
        raise ValueError(f"{url}: h1={page.h1}, canonical={page.canonicals}")
    descriptions = page.meta.get("description", [])
    if len(descriptions) != 1 or not descriptions[0].strip():
        raise ValueError(f"{url}: missing or duplicate description")
    if any("noindex" in value.lower() for value in page.meta.get("robots", [])):
        raise ValueError(f"{url}: noindex")


def sitemap():
    root = ElementTree.fromstring(fetch(SITE + "/sitemap.xml", xml=True))
    sections = {node.text for node in root.findall(".//{*}loc")}
    for section, prefix in (("groups", "group"), ("producers", "brand"), ("products", "product")):
        url = f"{SITE}/sitemap-{section}.xml"
        if url not in sections:
            raise ValueError(f"Missing section {section}")
        entries = ElementTree.fromstring(fetch(url, xml=True)).findall("{*}url")
        urls = [node.findtext("{*}loc") for node in entries]
        if not urls or any(not value.startswith(f"{SITE}/{prefix}/") for value in urls):
            raise ValueError(f"Empty or invalid {section}")
        if len(set(urls)) != len(urls) or not all(node.findtext("{*}lastmod") for node in entries):
            raise ValueError(f"Duplicate URL or missing modification date in {section}")
        yield urls


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("lists", type=Path, nargs="*")
    args = parser.parse_args()
    sections = list(sitemap())
    print("Sitemap counts:", list(map(len, sections)), flush=True)
    urls = [SITE + "/", *(items[0] for items in sections)]
    if args.lists:
        urls = [line.strip() for path in args.lists for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
        valid = {url for items in sections for url in items}
        if not urls or len(set(urls)) != len(urls) or set(urls) - valid:
            raise ValueError("Empty list, duplicate or stale URL")
    for number, url in enumerate(urls, 1):
        try:
            check(url)
        except (OSError, ValueError):
            sleep(4)
            check(url)
        if number % 25 == 0:
            print(f"{number} checked", flush=True)
        if args.lists:
            sleep(0.25)
    print(f"OK: {len(urls)} indexable pages")


if __name__ == "__main__":
    main()
