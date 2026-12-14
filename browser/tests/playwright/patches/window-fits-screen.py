r"""
A drawn identity's window fits the screen it claims, on every OS, headless.

No real window reaches past the screen's available area, except the one way
stock Windows does: a maximized window sits at -8,-8 and is 16 px wider and
taller than the work area, its resize borders off-screen. Headless draws the
window frame itself now (window-frame-headless.patch): GNOME's for a Linux
identity, while the launcher sizes the window from its own recorded chrome. A
frame the launcher did not count would make outerWidth exceed availWidth, which
a page reads in one line.

Several fresh launches per OS, each a new drawn identity:

    fits      outerWidth <= availWidth and outerHeight <= availHeight
    windows   or exactly the maximized form: at -8,-8, avail + 16 on each axis

    python browser/tests/playwright/patches/window-fits-screen.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import launch_kwargs  # noqa: E402

LAUNCHES = 6
READ = """() => ({outer: [outerWidth, outerHeight], inner: [innerWidth, innerHeight],
  avail: [screen.availWidth, screen.availHeight], at: [screenX, screenY]})"""


def maximized_windows(got: dict) -> bool:
    (ow, oh), (aw, ah), (x, y) = got["outer"], got["avail"], got["at"]
    return (x, y) == (-8, -8) and (ow, oh) == (aw + 16, ah + 16)


def main() -> int:
    from camoucat.sync_api import Camoucat

    failures = []
    for os_name in ("linux", "windows", "macos"):
        for _ in range(LAUNCHES):
            with Camoucat(**launch_kwargs(os=os_name, headless=True, i_know_what_im_doing=True)) as browser:
                page = browser.new_page()
                page.goto("about:blank")
                got = page.evaluate(READ)
            (ow, oh), (aw, ah) = got["outer"], got["avail"]
            fits = ow <= aw and oh <= ah
            ok = fits or (os_name == "windows" and maximized_windows(got))
            print(f"  {os_name:7} {got}{'' if ok else '  <- past the screen'}")
            if not ok:
                failures.append(f"{os_name}: window {ow}x{oh} at {got['at']} in an available {aw}x{ah}")
    print()
    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print(f"PASS: every window fits its claimed screen ({LAUNCHES} launches per OS).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
