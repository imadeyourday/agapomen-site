"""Check a static site's horizontal reflow. Requires Playwright and Chromium."""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import quote

from playwright.sync_api import sync_playwright

WIDTHS = (320, 390, 561, 701, 761, 768, 901, 1024, 1440)

# These pages promise a direct route. Other pages still receive layout checks.
REQUEST_PAGES = (
    "index.html", "mitra/index.html", "corrections.html", "free-reading.html",
    "try/index.html", "journal/index.html", "readings/index.html",
    "how-we-work/index.html", "journal/a-question-worth-answering/index.html",
    "journal/editions/first-invitation/index.html",
    "journal/editions/revised-invitation/index.html",
    "readings/the-last-shot/index.html", "readings/the-returned-book/index.html",
    "i-picked-jupiter.html", "five-minutes-in.html",
    "note-001.html", "note-002.html", "note-003.html",
)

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


def check_prompt_builder(page, origin):
    page.goto(origin + "try/")
    source = page.locator("#source-text")
    output = page.locator("#prompt-text")
    copy = page.get_by_role("button", name="Copy prompt")
    decision = "Repair my bike on Saturday or borrow one for the ride?"
    source.fill(decision)
    decision_prompt = output.inner_text()
    assert decision_prompt.startswith(decision + "\n\n") and decision_prompt != decision

    page.get_by_role("radio", name="Improve a draft").check()
    draft_hint = page.locator("#field-hint")
    example_hint = page.locator('[data-intent="draft"] [data-example-hint]').text_content()
    assert draft_hint.inner_text() == example_hint
    source.fill("Book swap on Sunday.")
    assert draft_hint.inner_text() != example_hint and example_hint not in output.inner_text()
    assert output.inner_text().startswith("Book swap on Sunday.\n\n")
    assert output.inner_text().split("\n\n", 1)[1] != decision_prompt.split("\n\n", 1)[1]
    page.get_by_role("radio", name="Check a claim").check()
    claim_example = source.input_value()
    source.fill("")
    assert copy.is_disabled()
    page.get_by_role("button", name="Restore example").click()
    assert claim_example and source.input_value() == claim_example
    page.get_by_role("radio", name="Make a decision").check()
    assert source.input_value() == decision and output.inner_text() == decision_prompt

    # Intercept writes to avoid depending on the CI host's clipboard permissions.
    page.evaluate("""Object.defineProperty(navigator, 'clipboard', { value: {
        writeText: async text => {
            if (window.clipboardDenied) throw Error('denied');
            window.copiedPrompt = text;
        }
    } })""")
    copy.click()
    assert page.evaluate("window.copiedPrompt") == decision_prompt
    page.evaluate("window.clipboardDenied = true")
    copy.click()
    page.wait_for_function("getSelection().toString() === window.copiedPrompt")
    assert page.locator("#copy-status").inner_text()
    print("Prompt editing, intent switching, restore, copy and denied-clipboard fallback passed")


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
        print(f"Browser: {browser.version}")
        page.set_viewport_size({"width": 768, "height": 900})
        page.goto(origin + "corrections.html")
        print("Record heading width at 768px:",
              page.locator("#entry-three").bounding_box()["width"])

        # Follow the real keyboard route. Stop at the mail link without opening email.
        page.set_viewport_size({"width": 320, "height": 800})
        for path in REQUEST_PAGES:
            page.goto(origin + quote(path))
            page.add_style_tag(content=":root { font-size: 200% !important }")
            request = page.get_by_role("link", name="Request a correction or removal", exact=True)
            if request.count() != 1 or not request.is_visible():
                raise AssertionError(f"Missing or ambiguous request link: {path}")
            for _ in range(1 + page.locator("a, button, input, summary, [tabindex]").count()):
                page.keyboard.press("Tab")
                if request.evaluate("e => e === document.activeElement"):
                    break
            else:
                raise AssertionError(f"Request link unreachable by Tab: {path}")
            page.keyboard.press("Enter")
            page.wait_for_url(origin + "corrections.html#request-a-correction")
            page.wait_for_function("document.activeElement.id === 'request-a-correction'")
            page.keyboard.press("Tab")
            address = page.locator(":focus")
            assert address.get_attribute("href") == "mailto:hello@agapomen.org", path
            assert address.inner_text().strip() == "hello@agapomen.org", path
        print(f"{len(REQUEST_PAGES)} keyboard routes to the private email address passed")
        check_prompt_builder(page, origin)
        browser.close()
        server.shutdown()
    print(f"{len(files)} pages, {total} cases, {failed} failures")
    return int(failed > 0)


if __name__ == "__main__":
    raise SystemExit(main())

