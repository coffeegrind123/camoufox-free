"""
A page sees no resize events while the window settles at a fractional scale.

CamoufoxWindow.sys.mjs holds the window at the identity's size for five
seconds after launch. It measured the misfit in CSS pixels and resized by
them, but at a display scale of 1.25 a CSS pixel step moves the window by one
device pixel or two: the content area went 627.2, 628.8, 627.2, ... and never
reached the 628 asked for, and the hold resized back and forth for its whole
five seconds. A headless Windows identity at 1.25 fired 167 resize events at
the page in its first 3.8 s (2026-12-01), and ended a pixel off the identity's
innerHeight. A size between two device pixels (1265 CSS px at 1.5 is 1897.5)
has no exact fit either, and a hold that insisted on one flipped the same way.
Stock opens a window once, at one size.

The guard launches Windows identities at fractional scales and window sizes
that hit both cases, counts the resize events a page sees from the start of
its document, and checks innerWidth and innerHeight never change.

    python browser/tests/playwright/patches/startup-size-no-resize-churn.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import resolve_binary  # noqa: E402

# (scale, window): 1.25 at 1280x720 stepped over the content height; 1.5 at
# 1280x720 has a content width with no whole device pixel size.
CASES = [(1.25, (1280, 720)), (1.25, (1920, 1080)), (1.5, (1280, 720)), (1.75, (1366, 768))]
WATCH_MS = 6000  # past the hold's five seconds

RECORDER = """
window.__sizes = [[innerWidth, innerHeight]];
addEventListener('resize', () => window.__sizes.push([innerWidth, innerHeight]));
"""


def probe(binary, scale, window):
    from camoufox.sync_api import Camoufox

    with Camoufox(executable_path=str(binary), headless=True, os="windows", window=window,
                  config={"window.devicePixelRatio": scale}, i_know_what_im_doing=True) as browser:
        page = browser.new_page()
        page.add_init_script(RECORDER)
        page.goto("data:text/html,<body>settling</body>")
        page.wait_for_timeout(WATCH_MS)
        return page.evaluate("window.__sizes")


def main() -> int:
    failures = []
    binary = resolve_binary()
    for scale, window in CASES:
        sizes = probe(binary, scale, window)
        label = f"windows at {scale}, window {window[0]}x{window[1]}"
        resizes = len(sizes) - 1
        print(f"  {label}: {resizes} resize events, sizes {sorted(set(map(tuple, sizes)))}")
        if resizes:
            failures.append(f"{label}: {resizes} resize events in {WATCH_MS} ms, "
                            f"first {sizes[:4]}: stock opens a window at one size")

    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print(f"PASS: no resize events at {len(CASES)} fractional-scale launches")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
