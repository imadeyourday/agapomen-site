"""Check a static site's horizontal reflow. Requires Playwright and Chromium."""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import quote

from playwright.sync_api import sync_playwright

WIDTHS = (320, 390, 561, 701, 761, 768, 901, 1024, 1440)

# Measure text fragments, too. Clipping overflow can hide a scrollbar and lose text.
CHECK = r"""async ({scale, spacing}) => {
    const root = document.documentElement;
    const style = document.createElement('style');
    const size = parseFloat(getComputedStyle(root).fontSize) * scale;
    if (scale !== 1) style.textContent += `:root {font-size: ${size}px !important}`;
    if (spacing) style.textContent += '* {letter-spacing: .12em !important}';
    document.head.append(style);
    await document.fonts.ready;

    const width = root.clientWidth;
    const issues = [];
    for (const element of document.querySelectorAll(".correct-grid .entry h3, .correct-grid .entry p")) {
        const box = element.getBoundingClientRect();
        if (box.width + 1 < Math.min(240, element.closest(".entry").clientWidth))
            issues.push(element.tagName + " has only " + box.width.toFixed(1) + "px");
    }
    if (root.scrollWidth > width) issues.push(`page width ${root.scrollWidth}px`);
    const nodes = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const range = document.createRange();
    while (nodes.nextNode()) {
        const node = nodes.currentNode;
        const text = node.textContent.trim();
        const parent = node.parentElement;
        if (!text || getComputedStyle(parent).visibility !== 'visible') continue;
        range.selectNodeContents(node);
        for (const r of range.getClientRects()) {
            // Ignore empty boxes and unfocused skip links above the document.
            if (!r.width || !r.height || r.bottom + scrollY <= 0) continue;
            if (r.left < -0.5 || r.right > width + 0.5) {
                const excerpt = text.replace(/\s+/g, ' ').slice(0, 50);
                issues.push(`${parent.localName} "${excerpt}" x=${Math.floor(r.left)}..${Math.ceil(r.right)}`);
                break;
            }
        }
    }
    style.remove();
    return issues;
}"""


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="public site root")
    parser.add_argument("--chromium", help="browser binary (defaults to Playwright's)")
    parser.add_argument("--spacing", action="store_true",
                        help="also test both root sizes with 0.12em letter spacing")
    args = parser.parse_args()
    files = sorted(p.relative_to(args.directory).as_posix()
                   for p in args.directory.rglob("*.html") if p.is_file())
    if not files:
        parser.error("no HTML files under the specified directory")

    handler = partial(QuietHandler, directory=str(args.directory.resolve()))
    total = failed = 0
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        origin = f"http://127.0.0.1:{server.server_port}/"
        browser = pw.chromium.launch(executable_path=args.chromium)
        context = browser.new_context(service_workers="block", reduced_motion="reduce")
        context.route("**/*", lambda route: route.continue_()
                      if route.request.url.startswith(origin) else route.abort())
        page = context.new_page()
        for path in files:
            response = page.goto(origin + quote(path))
            if not response.ok:
                raise RuntimeError(f"{path} returned HTTP {response.status}")
            for width in WIDTHS:
                page.set_viewport_size({"width": width, "height": 900})
                for spacing in ([False, True] if args.spacing else [False]):
                    for scale in (1, 2):
                        total += 1
                        issues = page.evaluate(CHECK, {"scale": scale, "spacing": spacing})
                        if issues:
                            failed += 1
                            extra = " +0.12em" if spacing else ""
                            print(f"FAIL {path} {width}px {scale * 100}%{extra}")
                            for issue in issues:
                                print(f"  {issue}")
        browser.close()
        server.shutdown()
    print(f"{len(files)} pages, {total} cases, {failed} failures")
    return int(failed > 0)


if __name__ == "__main__":
    raise SystemExit(main())
