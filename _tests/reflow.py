"""Check reading, accessibility and recovery. Use --full for the legacy layout sweep."""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import quote

from playwright.sync_api import sync_playwright


def routine_layouts(path, spacing):
    # Every page at phone width with regular text and the hardest reading settings.
    yield 320, 1, False
    yield 320, 2, spacing
    # Exercise the shared shell at both sides of its actual CSS breakpoints.
    if path == "index.html":
        for width in (720, 721, 760, 761, 960, 961, 1440):
            yield width, 1, False
    if path in ("index.html", "readings/index.html", "try/index.html"):
        yield 761, 2, spacing
    if path == "corrections.html":  # record headings once collapsed to 14px
        yield 768, 1, False


def layouts(path, spacing, full, has_panels):
    # Open every disclosure for the stress case. Keep the wider sweep a superset.
    cases = [(w, scale, spaced, has_panels and scale == 2)
             for w, scale, spaced in routine_layouts(path, spacing)]
    if full:
        cases.extend((w, scale, spaced, expanded)
                     for w in (320, 390, 561, 701, 761, 768, 901, 1024, 1440)
                     for scale in (1, 2)
                     for spaced in ([False, True] if spacing else [False])
                     for expanded in ([False, True] if has_panels else [False]))
    return sorted(set(cases), key=lambda case: (case[3], case[0], case[1], case[2]))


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
    // Links can fit on screen and still run together on a wrapped row.
    const links = [...document.querySelectorAll(".footer-links a")];
    for (let i = 1; i < links.length; i++) {
        const prev = links[i-1].getBoundingClientRect(), next = links[i].getBoundingClientRect();
        if (next.top < prev.bottom - 1 && next.left - prev.right < 8) {
            issues.push("Footer links run together near " + links[i].innerText);
            break;
        }
    }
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


def check_reading_routes(page, origin, width):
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

    page.set_viewport_size({"width": width, "height": 850})
    page.goto(origin)
    destination("#home")
    assert page.locator("main img").evaluate("img => img.naturalWidth > 0")
    follow("/words/", ".site-nav")
    # A newcomer can try a wording in the reader, not just read an essay.
    destination("#book=1JN&chapter=4&verse=12&edition=webu-complete-2026-11-22")
    destination("#words")
    for label in ("Open 1 John 4:12", "Browse word choices"):
        assert page.get_by_role("link", name=label, exact=True).is_visible(), label
    destination("study-1john4-12-v0.4")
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
    # A request for no contact must replace even a fully revised draft.
    page.get_by_role("link", name="Try revising an apology").click()
    panel = page.locator("#apology")
    for edit in panel.locator("fieldset input").all():
        edit.press("Space")
    draft = panel.locator("#message")
    assert draft.inner_text().strip() == "I posted your photo without asking. I’m sorry. I’ve taken it down."
    boundary = panel.get_by_role("checkbox", name="What if they asked for no contact?")
    boundary.press("Space")
    assert not draft.is_visible() and panel.get_by_text("Leave it unsent", exact=True).is_visible()
    assert panel.locator("fieldset input").first.is_disabled()
    boundary.press("Space")
    assert draft.is_visible() and "Are we okay?" not in draft.inner_text()
    print(f"Words, passage, supper replies, Journal return and apology passed at {width}px")


def check_together(page, origin):
    page.goto(origin)
    page.get_by_role("link", name="Read together", exact=True).click()
    page.wait_for_url(origin + "readings/read-together/")
    verses = page.locator("#verses blockquote")
    assert verses.locator(".verse-num").all_text_contents() == ["7", "8"]
    assert "God is love." in verses.inner_text()
    toggle = page.get_by_label("Larger print")
    size = "el => parseFloat(getComputedStyle(el).fontSize)"
    original = verses.evaluate(size)
    toggle.press("Space")
    assert verses.evaluate(size) > original
    page.set_viewport_size({"width": 320, "height": 850})
    issues = page.evaluate(CHECK, {"scale": 2, "spacing": True})
    assert not issues, issues
    toggle.press("Space")
    assert verses.evaluate(size) == original
    page.get_by_role("link", name="Help finding accessible books").click()
    page.wait_for_url(origin + "free-reading.html#accessible-books")
    help_section = page.locator("#accessible-books")
    assert help_section.locator('a[href="tel:+18886577323"]').is_visible()
    assert help_section.locator('a[href="https://www.loc.gov/nls/how-to-enroll/"]').is_visible()
    help_section.locator('a[href="#listen"]').click()
    page.wait_for_url(origin + "free-reading.html#listen")
    assert page.locator("header.page-lead a[href='#listen']").is_visible()
    assert page.locator('#listen a[href="https://bible.agapomen.org/#book=1JN&chapter=4&verse=12&edition=webu-complete-2026-11-22"]').is_visible()
    assert page.locator('main a[href="https://bible.agapomen.org/#words"]').is_visible()
    assert page.locator('#listen a[href="/words/"]').is_visible()
    for control in ("Text and page", "Voice and speed"):
        assert page.locator("#listen").get_by_text(control, exact=True).is_visible()
    assert page.locator("#moving").is_visible()
    print("Read together, enlarge text, reach the library and find spoken or personal readings")


def check_correction(page, origin, path):
    request = page.get_by_role("link", name="Request a correction or removal", exact=True)
    # Follow the actual keyboard route, stopping before opening an email app.
    for _ in range(1 + page.locator("a, button, input, summary, [tabindex]").count()):
        page.keyboard.press("Tab")
        if request.evaluate("e => e === document.activeElement"):
            break
    else:
        raise AssertionError(f"Correction link unreachable by Tab: {path}")
    page.keyboard.press("Enter")
    page.wait_for_url(origin + "corrections.html#request-a-correction")
    page.wait_for_function("document.activeElement.id === 'request-a-correction'")
    page.keyboard.press("Tab")
    address = page.locator(":focus")
    assert address.get_attribute("href") == "mailto:hello@agapomen.org", path
    assert address.inner_text().strip() == "hello@agapomen.org", path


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
                        help="stress enlarged text with extra letter spacing")
    parser.add_argument("--full", action="store_true",
                        help="also sweep the historical widths and keyboard routes")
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
        page.set_default_timeout(6000)
        for path in files:
            response = page.goto(origin + quote(path))
            if not response.ok:
                raise RuntimeError(f"{path} returned HTTP {response.status}")
            menu = page.locator(".site-nav a")
            assert menu.all_text_contents() == ["Bible Wide Open", "Words", "Read", "Journal", "About"], path
            assert menu.evaluate_all("links => links.map(a => a.getAttribute('href'))") == [
                "https://bible.agapomen.org/#home", "/words/", "/readings/", "/journal/", "/about/"
            ], path
            assert page.locator("h1").count() == 1, path
            request = page.get_by_role("link", name="Request a correction or removal", exact=True)
            assert request.count() == 1 and request.is_visible(), path
            assert request.evaluate("a => a.tabIndex >= 0 && !a.closest('[inert]')"), path
            assert request.evaluate("a => a.href") == origin + "corrections.html#request-a-correction", path
            panels = page.locator("main details")
            opened = False
            for width, scale, spacing, expanded in layouts(path, args.spacing, args.full, bool(panels.count())):
                if expanded and not opened:
                    panels.evaluate_all("xs => xs.forEach(x => x.open = true)")
                    opened = True
                page.set_viewport_size({"width": width, "height": 900})
                total += 1
                issues = page.evaluate(CHECK, {"scale": scale, "spacing": spacing})
                if issues:
                    failed += 1
                    print(f"FAIL {path} {width}px {scale}x spacing={spacing} open={expanded}: {issues}")
        print(f"{len(files)} pages checked for navigation, headings, corrections and reflow")
        # Distinct paths through a withdrawal, interactive controls and a same-page link.
        page.set_viewport_size({"width": 320, "height": 800})
        keyboard_routes = files if args.full else ("note-001.html", "try/index.html", "corrections.html")
        for path in keyboard_routes:
            page.goto(origin + quote(path))
            page.add_style_tag(content=":root { font-size: 200% !important }")
            check_correction(page, origin, path)
        print("Reach correction instructions and private email by keyboard")
        check_prompt_builder(page, origin)
        check_draft_undo(page)
        for width in ((320, 1024, 390) if args.full else (390,)):
            check_reading_routes(page, origin, width)
        check_together(page, origin)
        browser.close()
        server.shutdown()
    print(f"Chromium {browser.version} · {total} layout checks · {failed} failures")
    return int(failed > 0)


if __name__ == "__main__":
    raise SystemExit(main())

