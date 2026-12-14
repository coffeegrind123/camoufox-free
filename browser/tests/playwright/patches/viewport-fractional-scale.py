"""
page.set_viewport_size() returns at a fractional devicePixelRatio.

Juggler answered Page.setViewportSize once the page's innerWidth and innerHeight
equalled the request, read unrounded. At a fractional ratio a size need not be a
whole number of device pixels (601 CSS px at 1.25 is 751.25), and the call never
returned: 1.25 is a common Windows display scale (#693).

The guard pins each ratio through window.devicePixelRatio and sets consecutive
heights, then widths, on one page. Gecko holds a whole number of app units per
device pixel, 60 per CSS px, so 1.75 is really 60/34, as in Firefox at 175 %.
Every call must return. The page must read the request exactly when it is a
whole number of device pixels, and within one CSS px otherwise.

It then asks for a size the page already has while a navigation has committed and
a held stylesheet keeps the new document from having a root frame: that call must
return too, and no resize event follows it.

It cannot see: a wait that resolves too early (with the wait widened to one CSS
px it stayed green, lang315/camoufox run 49115443489), a headful window, Windows or macOS widgets
unless it runs there, the un-awaited size update when a tab opens, a page
without a viewport, a page zoom other than 1, or a ratio set by the context's
device_scale_factor.

    python browser/tests/playwright/patches/viewport-fractional-scale.py
"""

import asyncio
import http.server
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import resolve_binary  # noqa: E402

RATIOS = (1.0, 1.25, 1.5, 1.75)
# The last is a whole number of device pixels at 60/34 too (both are multiples of 17).
SIZES = [(1000, h) for h in (600, 601, 602, 603)] + [(w, 600) for w in (1001, 1002, 1003)] + [(1003, 612)]
HELD = (1000, 600)  # asked for again during a navigation
DEADLINE_S = 15  # a resize takes well under a second; the hang never ends
READ = """() => ({
  inner: [innerWidth, innerHeight],
  visual: [visualViewport.width, visualViewport.height],
  dpr: devicePixelRatio,
  resolution: matchMedia(`(resolution: ${devicePixelRatio}dppx)`).matches,
})"""


class Site(http.server.ThreadingHTTPServer):
    """"/held" is a page whose stylesheet is not answered until release is set."""

    daemon_threads = True

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            sheet = self.path == "/held.css"
            if sheet:
                self.server.release.wait(60)
            self.send_response(200)
            self.send_header("Content-Type", "text/css" if sheet else "text/html")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            link = b"<link rel=stylesheet href=/held.css>" if self.path == "/held" else b""
            self.wfile.write(b"" if sheet else b"<!doctype html>" + link + b"<body></body>")

        def log_message(self, *args):
            pass

    def __init__(self):
        super().__init__(("127.0.0.1", 0), self._Handler)
        self.release = threading.Event()
        self.url = f"http://127.0.0.1:{self.server_address[1]}"
        threading.Thread(target=self.serve_forever, daemon=True).start()


async def returns(page, width, height):
    """Whether set_viewport_size returns within the deadline. A hung call stays
    pending: closing the browser fails it, and nothing waits for that."""
    call = asyncio.ensure_future(page.set_viewport_size({"width": width, "height": height}))
    call.add_done_callback(lambda c: c.cancelled() or c.exception())
    done, _ = await asyncio.wait({call}, timeout=DEADLINE_S)
    if done:
        call.result()
    return bool(done)


def failures_for(units, want, got):
    for axis, size, read in zip(("width", "height"), want, got["inner"]):
        whole = size * 60 % units == 0
        if abs(read - size) > (0 if whole else 1):
            yield f"{axis} reads {read} for {size}, {'a whole number' if whole else 'not a whole number'} of device pixels"


async def probe(binary, ratio):
    from camoucat.async_api import AsyncCamoucat

    failures = []
    units = round(60 / ratio)  # app units per device pixel
    async with AsyncCamoucat(executable_path=str(binary), headless=True, os="linux",
                             config={"window.devicePixelRatio": ratio},
                             i_know_what_im_doing=True) as browser:
        # no_viewport: a context viewport would override the ratio with its device_scale_factor.
        page = await browser.new_page(no_viewport=True)
        await page.set_content("<!doctype html><body></body>")
        state = await page.evaluate(READ)
        # devicePixelRatio is the config's whatever scale layout uses; the media query is layout's.
        if abs(state["dpr"] - 60 / units) > 1e-6 or not state["resolution"]:
            return [f"SETUP-INVALID: ratio {ratio} is not pinned: {state}"]
        for want in SIZES:
            label = f"ratio {ratio}, {want[0]}x{want[1]}"
            done = await returns(page, *want)
            got = await page.evaluate(READ)
            print(f"  {label}: {'returned' if done else 'HUNG'} {got}", flush=True)
            if not done:
                failures.append(f"{label}: set_viewport_size did not return in {DEADLINE_S} s, page reads {got['inner']}")
                continue
            failures += [f"{label}: {f}" for f in failures_for(units, want, got)]

        label = f"ratio {ratio}, {HELD[0]}x{HELD[1]} during a navigation"
        site = Site()
        await page.goto(site.url)
        await returns(page, *HELD)
        await page.goto(site.url + "/held", wait_until="commit")
        done = await returns(page, *HELD)
        got = await page.evaluate(READ)
        rooted = await page.evaluate("() => document.documentElement.getBoundingClientRect().width")
        print(f"  {label}: {'returned' if done else 'HUNG'} {got}, root element {rooted} px wide", flush=True)
        if not done:
            failures.append(f"{label}: set_viewport_size did not return in {DEADLINE_S} s, page reads {got['inner']}")
        site.release.set()
        await page.wait_for_load_state()
        site.shutdown()
    return failures


async def run() -> list:
    binary = resolve_binary()
    failures = []
    for ratio in RATIOS:
        failures += await probe(binary, ratio)
    return failures


def main() -> int:
    failures = asyncio.run(run())
    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print(f"PASS: every set_viewport_size returned at ratios {', '.join(map(str, RATIOS))} with the size the window holds")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
