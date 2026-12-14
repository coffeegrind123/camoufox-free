r"""
Verify launcher prefs are applied at STARTUP, and that a pref which cannot be
applied stops the launch.

Playwright's non-persistent launch writes no user.js: firefox_user_prefs only
reach the browser through juggler's Browser.enable, after startup. Anything Gecko
reads while starting up raced or never applied -- intl.locale.requested lost the
race against the parent's pre-created dom.properties bundle on Windows
(fr-FR validation messages English in 3 of 4 launches), and mirror-once prefs
were ignored. The launchers therefore also pass the prefs as CAMOU_PREFS_1..N,
which libpref applies right after user.js (startup-launcher-prefs.patch) and
browser/settings/camoucat.cfg applies again, stopping the launch on a bad one.

The guard passes a page-visible pref ONLY through CAMOU_PREFS_1 (not through
firefox_user_prefs, so juggler never sets it): dom.gamepad.enabled=false removes
navigator.getGamepads ([Pref="dom.gamepad.enabled"]). A control launch without
it must still expose getGamepads, so the check is not vacuous.

A `once` pref must take effect too. Autoconfig runs after Firefox has frozen
every `once` mirror, so modules/libpref (startup-launcher-prefs.patch) applies
CAMOU_PREFS right after user.js. dom.webgpu.external-texture.enabled is one:
off Windows and macOS GPUDevice.importExternalTexture is absent by default, and
passed through CAMOU_PREFS it must appear. WebGPU needs a secure context, so the
probe runs on http://127.0.0.1, against a control launch without the pref.

The loader used to return silently on JSON it could not parse and swallow each
pref that failed to set, so a launch ran on with identity prefs missing. Three
launches of the bare binary take a screenshot: unparseable JSON and a pref of
the wrong type must quit without it and name CAMOU_PREFS on stderr; a good pref
must still start normally.

    python browser/tests/playwright/patches/startup-prefs.py
"""

import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import resolve_binary  # noqa: E402

LOADER_CASES = [
    ("unparseable JSON", '{"browser.startup.page":', False),
    ("a string for an integer pref", '{"browser.startup.page":"one"}', False),
    ("a valid pref", '{"browser.startup.page":1}', True),
]


def gamepads_type(binary: Path, env=None) -> str:
    from camoucat.sync_api import Camoucat
    # On top of the caller's environment: an env= replaces it whole.
    with Camoucat(headless=True, executable_path=str(binary), env={**os.environ, **(env or {})},
                  i_know_what_im_doing=True) as b:
        page = b.new_page()
        page.goto("about:blank")
        return page.evaluate("typeof navigator.getGamepads")


class _Blank(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"<!doctype html><title>blank</title>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def external_texture(binary: Path, prefs: dict) -> str:
    """Whether GPUDevice.prototype has importExternalTexture, with prefs only in CAMOU_PREFS_1."""
    from camoucat.sync_api import Camoucat
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Blank)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        env = {**os.environ, "CAMOU_PREFS_1": json.dumps(prefs)}
        # dom.webgpu.enabled also as a user pref: a Linux identity's launcher
        # turns WebGPU off through juggler after startup, which hides GPUDevice.
        with Camoucat(headless=True, executable_path=str(binary), env=env,
                      firefox_user_prefs={"dom.webgpu.enabled": True},
                      i_know_what_im_doing=True) as b:
            page = b.new_page()
            page.goto(f"http://127.0.0.1:{server.server_address[1]}/")
            return page.evaluate(
                "typeof GPUDevice == 'undefined' ? 'no GPUDevice'"
                " : String('importExternalTexture' in GPUDevice.prototype)")
    finally:
        server.shutdown()
        server.server_close()


def bare_launch(binary: Path, prefs: str):
    """Whether a bare launch got as far as its screenshot (None if it hung), and its output."""
    with tempfile.TemporaryDirectory() as tmp:
        shot = Path(tmp) / "shot.png"
        try:
            proc = subprocess.run(
                [str(binary), "--headless", "--no-remote", "--profile", tmp,
                 "--screenshot", str(shot), "about:blank"],
                env=dict(os.environ, CAMOU_PREFS_1=prefs),
                capture_output=True, text=True, timeout=120,
            )
        except subprocess.TimeoutExpired:
            return None, ""
        return shot.exists(), proc.stdout + proc.stderr


def main() -> int:
    binary = resolve_binary()
    failures = []

    control = gamepads_type(binary)
    applied = gamepads_type(binary, env={"CAMOU_PREFS_1": json.dumps({"dom.gamepad.enabled": False})})
    print(f"  control launch        : typeof navigator.getGamepads = {control}")
    print(f"  CAMOU_PREFS_1 applied : typeof navigator.getGamepads = {applied}")
    if control != "function":
        failures.append(f"control launch: getGamepads is {control} (expected function) -- check is vacuous")
    if applied != "undefined":
        failures.append("a pref passed via CAMOU_PREFS was not applied at startup (camoucat.cfg block missing?)")

    webgpu = {"dom.webgpu.enabled": True}
    once_control = external_texture(binary, {**webgpu, "dom.webgpu.external-texture.enabled": False})
    once_applied = external_texture(binary, {**webgpu, "dom.webgpu.external-texture.enabled": True})
    print(f"  once pref, control    : importExternalTexture in GPUDevice.prototype = {once_control}")
    print(f"  once pref, applied    : importExternalTexture in GPUDevice.prototype = {once_applied}")
    if once_control != "false":
        failures.append(f"once-pref control launch: {once_control} (expected false) -- check is vacuous")
    if once_applied != "true":
        failures.append("a `once` pref passed via CAMOU_PREFS did not take effect "
                        "(applied after the once mirrors froze? startup-launcher-prefs.patch)")

    for label, prefs, should_start in LOADER_CASES:
        started, output = bare_launch(binary, prefs)
        reported = "CAMOU_PREFS could not be applied" in output
        print(f"  {label}: started={started} reported={reported}")
        if started is None:
            failures.append(f"{label}: the browser hung at startup")
            continue
        if started != should_start:
            failures.append(f"{label}: the browser {'did not start' if should_start else 'started anyway'}")
        if reported == should_start:
            failures.append(f"{label}: stderr {'reported an error' if should_start else 'said nothing'}")

    print()
    if failures:
        for f in failures:
            print(f"FAIL: {f}")
        return 1
    print("PASS: CAMOU_PREFS applies at startup, `once` prefs included, and a pref it cannot apply stops the launch.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
