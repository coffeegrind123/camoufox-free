"""
PublicKeyCredential.getClientCapabilities() answers as Firefox on the claimed OS.

Stock picks six of its values at compile time (PublicKeyCredential.cpp,
159.0.1): a platform authenticator, hybrid transport and largeBlob on Windows
and macOS, the credential protection extensions everywhere but macOS. A Linux
build under a Windows identity reported four of them false, where Windows
Firefox reports true (daijro/camoufox#1124). webauthn-claimed-os.patch makes
them follow the claimed OS.

    python browser/tests/playwright/patches/webauthn-claimed-os.py
"""

import http.server
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import launch_kwargs  # noqa: E402

PLATFORM_KEYS = ["extension:largeBlob", "hybridTransport", "passkeyPlatformAuthenticator",
                 "userVerifyingPlatformAuthenticator"]
PROTECTION_KEYS = ["extension:credentialProtectionPolicy", "extension:enforceCredentialProtectionPolicy"]
# Stock 159.0.1 on each OS, from its compile-time branches.
EXPECTED = {
    "windows": {**dict.fromkeys(PLATFORM_KEYS, True), **dict.fromkeys(PROTECTION_KEYS, True)},
    "macos": {**dict.fromkeys(PLATFORM_KEYS, True), **dict.fromkeys(PROTECTION_KEYS, False)},
    "linux": {**dict.fromkeys(PLATFORM_KEYS, False), **dict.fromkeys(PROTECTION_KEYS, True)},
}


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<!doctype html><body>webauthn</body>")


def capabilities(os_name, url):
    from camoufox.sync_api import Camoufox

    with Camoufox(**launch_kwargs(os=os_name)) as browser:
        page = browser.new_page()
        # 127.0.0.1 is a secure context, which PublicKeyCredential needs.
        page.goto(url)
        return page.evaluate("PublicKeyCredential.getClientCapabilities()")


def main() -> int:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    failures = []
    keys = {}
    try:
        for os_name, want in EXPECTED.items():
            got = capabilities(os_name, url)
            keys[os_name] = sorted(got)
            wrong = {k: got.get(k) for k, v in want.items() if got.get(k) is not v}
            print(f"  {os_name}: {wrong or 'as stock'}")
            if wrong:
                failures.append(f"{os_name} identity: {wrong}, stock {os_name} has "
                                f"{ {k: want[k] for k in wrong} }")
    finally:
        server.shutdown()

    if len({tuple(v) for v in keys.values()}) != 1:
        failures.append(f"the key set differs between identities: {keys}")

    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print("PASS: getClientCapabilities() answers as stock on each claimed OS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
