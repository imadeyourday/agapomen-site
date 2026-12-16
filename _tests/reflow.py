"""Check a static site's horizontal reflow. Requires Playwright and Chromium."""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import quote

from playwright.sync_api import sync_playwright

WIDTHS = (320, 390, 561, 701, 761, 768, 901, 1024, 1440)

# Check every public HTML page, including legacy notices.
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


def check_reading_routes(page, origin):
    bible = "https://bible.agapomen.org/"
    james = "/readings/is-religion-itself-the-problem/"
    john = "/readings/the-breakfast-was-already-cooking/"
    journal = "/journal/when-a-beautiful-sentence-leaves-something-out/"
    inquiry = "/readings/surrender-and-responsibility/"

    def follow(path, scope="main"):
        link = page.locator(f'{scope} a[href="{path}"]').first
        link.click()
        page.wait_for_url(origin + path.lstrip("/"))

    def destination(path):
        assert page.locator(f'main a[href="{bible + path}"]').first.is_visible(), path

    def read_here(numbers):
        details = page.locator(".read-here")
        if details.count():
            assert not details.locator(".passage").is_visible()
            details.locator("summary").focus()
            page.keyboard.press("Enter")
        passage = page.locator(".passage")
        assert passage.is_visible()
        assert passage.locator(".verse-num").all_text_contents() == numbers
        assert "World English Bible Updated" in passage.locator("figcaption").inner_text()
        assert passage.locator("figcaption a").get_attribute("href").startswith(bible + "read/")

    for width in (320, 390, 1024):
        page.set_viewport_size({"width": width, "height": 850})
        page.goto(origin)
        destination("#home")
        assert page.locator("main img").evaluate("img => img.naturalWidth > 0")
        follow("/words/", ".site-nav")
        destination("study-acts4-24-v0.3")
        follow(james)
        read_here(["26", "27"])
        assert page.locator(".passage mark").all_text_contents() == ["religion", "religion"]
        assert page.locator('main a[href^="mailto:hello@agapomen.org?subject=James"]').is_visible()
        destination("read/james/1#verse-27")
        destination("study-james1-26-v0.2#from=27")
        page.go_back()
        assert page.url == origin + "words/"
        follow("/about/#origin")
        read_here(["7"])
        destination("read/1-john/4#verse-7")
        follow("/readings/", ".site-nav")
        assert page.locator('.site-nav [aria-current="page"]').inner_text() == "Read"
        follow(john)
        read_here(["9", "10"])
        destination("read/john/21")
        page.locator('a[href="#supper"]').click()
        page.wait_for_url(origin + john.lstrip("/") + "#supper")
        replies = page.locator("#supper details")
        assert replies.count() == 3
        for reply in replies.all():
            reply.locator("summary").focus()
            page.keyboard.press("Enter")
            assert reply.locator("p").is_visible()
            page.keyboard.press("Space")
            assert not reply.locator("p").is_visible()
        follow(journal)
        read_here(["17", "18", "19"])
        follow(john)
        follow("/journal/", ".site-nav")
        follow(journal)
        follow("/readings/", ".site-nav")
        follow(inquiry)
        read_here(["30", "33", "34"])
        destination("read/matthew/6")
    print("Word, chapter, reading, Journal and return routes passed at 320, 390 and 1024px")


def check_draft_undo(page):
    choices = page.locator('input[name="intent"]')
    source = page.locator("#source-text")
    restore = page.locator("#use-example")
    for n in range(3):
        choices.nth(n).check()
        text = f"  A thought {n} — ἀγαπῶμεν\nAnother line.  "
        source.fill(text)
        restore.click()
        assert source.input_value() != text
        choices.nth((n + 1) % 3).check()
        assert source.input_value() != text
        choices.nth(n).check()
        assert restore.inner_text() == "Undo restore"
        restore.click()
        assert source.input_value() == text
        assert source.evaluate("e => document.activeElement === e")
        restore.click()
        source.fill("A later edit")
        assert restore.inner_text() == "Restore example"
    print("Three independent drafts survived restore, task switching and undo")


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
            menu = page.locator(".site-nav a")
            assert menu.all_text_contents() == ["Living Bible", "Words", "Read", "Journal", "About"], path
            assert menu.evaluate_all("links => links.map(a => a.getAttribute('href'))") == [
                "https://bible.agapomen.org/#home", "/words/", "/readings/", "/journal/", "/about/"
            ], path
            assert page.locator("h1").count() == 1, path
            panels = page.locator("main details")
            for expanded in ([False, True] if panels.count() else [False]):
                if expanded:
                    panels.evaluate_all("elements => elements.forEach(e => e.open = true)")
                for width in WIDTHS:
                    page.set_viewport_size({"width": width, "height": 900})
                    for spacing in ([False, True] if args.spacing else [False]):
                        for scale in (1, 2):
                            total += 1
                            issues = page.evaluate(CHECK, {"scale": scale, "spacing": spacing})
                            if issues:
                                failed += 1
                                extra = " +0.12em" if spacing else ""
                                print(f"FAIL {path} expanded={expanded} {width}px {scale * 100}%{extra}")
                                for issue in issues:
                                    print(f"  {issue}")
        print(f"Browser: {browser.version}")
        page.set_viewport_size({"width": 768, "height": 900})
        page.goto(origin + "corrections.html")
        print("Record heading width at 768px:",
              page.locator("#entry-three").bounding_box()["width"])

        # Follow the real keyboard route. Stop at the mail link without opening email.
        page.set_viewport_size({"width": 320, "height": 800})
        for path in files:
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
        print(f"{len(files)} keyboard routes to the private email address passed")
        check_prompt_builder(page, origin)
        check_draft_undo(page)
        check_reading_routes(page, origin)
        browser.close()
        server.shutdown()
    print(f"{len(files)} pages, {total} cases, {failed} failures")
    return int(failed > 0)


if __name__ == "__main__":
    raise SystemExit(main())

