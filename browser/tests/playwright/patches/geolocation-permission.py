"""
Verify a configured position follows Firefox's permission flow
(geolocation-spoofing.patch).

The patch used to answer every geolocation request whenever `geolocation:*`
was set, without asking, so a page that had been granted nothing read
`permissions.query({name: 'geolocation'})` as "prompt" and still got a
position at once. Stock Firefox never does both: with the permission at
"prompt" a request waits for the user's answer (stock 159.0.1 on Windows 11,
parity lab 2026-11-30: "prompt", no position within the probe's timeout).

What PASS means:
    ungranted  the permission reads "prompt" and no position arrives within
               WAIT_S (the request waits for an answer, or is refused)
    granted    a context given the geolocation permission reads "granted" and
               gets the configured position

    python browser/tests/playwright/patches/geolocation-permission.py
"""

import functools
import http.server
import math
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import launch_kwargs  # noqa: E402

LAUNCH = (48.8566, 2.3522)
WAIT_S = 5
READ = """(waitMs) => new Promise(async (resolve) => {
  const state = (await navigator.permissions.query({name: 'geolocation'})).state;
  const timer = setTimeout(() => resolve({state, outcome: 'waiting'}), waitMs);
  navigator.geolocation.getCurrentPosition(
    p => { clearTimeout(timer); resolve({state, outcome: 'position', at: [p.coords.latitude, p.coords.longitude]}); },
    e => { clearTimeout(timer); resolve({state, outcome: 'error ' + e.code}); });
})"""


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def main() -> int:
    from camoufox.sync_api import Camoufox

    site = tempfile.mkdtemp()
    Path(site, "p.html").write_text("<!doctype html><body>x</body>")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=site))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/p.html"
    config = {"geolocation:latitude": LAUNCH[0], "geolocation:longitude": LAUNCH[1]}

    failures = []
    try:
        with Camoufox(**launch_kwargs(config=config, i_know_what_im_doing=True)) as browser:
            for name, options in (("ungranted", {}), ("granted", {"permissions": ["geolocation"]})):
                context = browser.new_context(**options)
                page = context.new_page()
                page.goto(url)
                got = page.evaluate(READ, WAIT_S * 1000)
                print(f"  {name:9}: {got}")
                if name == "ungranted":
                    if got["state"] != "prompt":
                        failures.append(f"ungranted: the permission reads {got['state']!r}, expected 'prompt'")
                    if got["outcome"] == "position":
                        failures.append("ungranted: a position arrived without a grant, where stock Firefox "
                                        "waits for the user's answer")
                else:
                    if got["state"] != "granted":
                        failures.append(f"granted: the permission reads {got['state']!r}, expected 'granted'")
                    at = got.get("at") or []
                    if got["outcome"] != "position" or not all(
                            math.isclose(a, b, rel_tol=1e-9) for a, b in zip(at, LAUNCH)):
                        failures.append(f"granted: {got['outcome']} {at}, expected the configured {list(LAUNCH)}")
                context.close()
    finally:
        srv.shutdown()

    print()
    if failures:
        for f in failures:
            print(f"FAIL: {f}")
        return 1
    print("PASS: a configured position is given only where the permission is granted.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
