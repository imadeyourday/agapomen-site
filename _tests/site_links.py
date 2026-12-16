"""Validate local page, asset, and fragment links without network access."""

import argparse
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit


class Page(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.ids = set()
        self.links = []
        self.duplicates = []
        self.feed(path.read_text(encoding="utf-8"))

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            if attrs["id"] in self.ids:
                self.duplicates.append(attrs["id"])
            self.ids.add(attrs["id"])
        for attr in ("href", "src"):
            if attrs.get(attr):
                self.links.append(attrs[attr])
        if attrs.get("srcset"):
            self.links.extend(item.strip().split()[0]
                              for item in attrs["srcset"].split(","))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, default=Path("."))
    parser.add_argument("--refresh-assets", action="store_true",
                        help="update version tags on local stylesheets and scripts before checking")
    args = parser.parse_args()
    root = args.directory.resolve()
    pages = {p.resolve(): Page(p) for p in root.rglob("*.html")
             if ".git" not in p.parts and "node_modules" not in p.parts}
    if not pages:
        parser.error("no HTML files found")
    failures = []
    checked = 0
    for path, page in pages.items():
        name = path.relative_to(root)
        edits = {}
        failures.extend(f"{name}: duplicate id {value}"
                        for value in page.duplicates)
        for href in page.links:
            url = urlsplit(href)
            if url.scheme or url.netloc:
                continue
            checked += 1
            target = ((root / unquote(url.path).lstrip("/"))
                      if url.path.startswith("/")
                      else (path.parent / unquote(url.path))
                      if url.path else path).resolve()
            if target.is_dir():
                target /= "index.html"
            if not target.is_relative_to(root):
                failures.append(f"{name}: target outside site {href}")
            elif not target.is_file():
                failures.append(f"{name}: missing file {href}")
            elif target.suffix in {".css", ".js"}:
                # A changed file at the same URL once left returning readers on the old layout.
                version = sha256(target.read_bytes()).hexdigest()[:12]
                expected = f"{url.path}?v={version}"
                if href != expected:
                    if args.refresh_assets and not url.fragment and (not url.query or url.query.startswith("v=")):
                        edits[href] = expected
                    else:
                        failures.append(f"{name}: stale asset {href}, expected {expected}")
            elif url.fragment and target in pages:
                if unquote(url.fragment) not in pages[target].ids:
                    failures.append(f"{name}: missing fragment {href}")
        if edits:
            source = path.read_text(encoding="utf-8")
            for old, new in edits.items():
                for attr in ("href", "src"):
                    source = source.replace(f'{attr}="{old}"', f'{attr}="{new}"')
                if f'="{new}"' not in source:
                    failures.append(f"{name}: cannot refresh {old}")
            path.write_text(source, encoding="utf-8")
    for failure in failures:
        print("FAIL", failure)
    print(f"{len(pages)} HTML pages, {checked} local links, {len(failures)} failures")
    return bool(failures)


if __name__ == "__main__":
    raise SystemExit(main())
