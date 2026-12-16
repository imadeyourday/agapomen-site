# Reading checks

Run the same checks as the hosted job from the site root with Python, Playwright and Chrome.

```sh
python3 _tests/site_links.py .
python3 _tests/reflow.py . --spacing --chromium "$(which google-chrome)"
```

The first command checks local destinations, fragments and versions of stylesheets and scripts. After editing CSS or JavaScript, use `python3 _tests/site_links.py . --refresh-assets` and review the changed URLs. Each version is the first 12 hex characters of its file’s SHA-256 digest.

The browser checks every page at 320 pixels with ordinary type, then enlarged and spaced type with disclosures open. They exercise the shared layout at its breakpoints, the narrow correction record, three keyboard paths to corrections, draft recovery, the reading journeys and larger print. External destinations are checked by address here. Verify changed outside links separately before publishing.

Add `--full` to the browser command when changing the shared layout, investigating a device report or comparing coverage. This also runs the historical width and type combinations, keyboard correction route on every page and reading journeys on additional widths. Keep routine additions tied to a specific reader problem. Demonstrate that the check fails with the problem present.
