"""
A VideoFrame of a covered canvas holds the placeholder, as getImageData does.

With the canvas covered (the RFP canvas targets on; canvas_noise=True, or the
automatic cover for another OS or GPU) getImageData returns Firefox's random
placeholder, but a VideoFrame made of the same canvas returned its real pixels
through copyTo(): the host's rendering, which the cover exists to hide
(daijro/camoufox#1133; on beta.35 copyTo() matched the uncovered readback
byte for byte). So did a VideoFrame of an ImageBitmap of the canvas, of an
OffscreenCanvas, and of such a bitmap sent to a worker.
video-frame-canvas-readback.patch makes each of them the placeholder.

Firefox's placeholder repeats 32 random bytes (GeneratePlaceholderCanvasData),
so a read that is the placeholder repeats with a period of 32 bytes; a drawn
canvas does not. Uncovered, every path still returns the drawing.

    python browser/tests/playwright/patches/video-frame-canvas-readback.py
"""

import http.server
import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import launch_kwargs  # noqa: E402

PAGE = rb"""<!doctype html><body><script>
const W = 64, H = 32;
const draw = (c) => {
  const x = c.getContext('2d');
  x.fillStyle = '#f60'; x.fillRect(0, 0, W, H);
  x.fillStyle = '#069'; x.font = '14px sans-serif'; x.fillText('Cwm fjord', 2, 20);
  x.beginPath(); x.arc(50, 16, 9, 0, 6.28); x.strokeStyle = '#3a3'; x.stroke();
};
// Whether a buffer repeats with a period of 32 bytes: the placeholder does.
const periodic = (buf) => {
  const a = new Uint8Array(buf.buffer || buf);
  for (let i = 32; i < a.length; i++) if (a[i] !== a[i - 32]) return false;
  return true;
};
const frameBytes = async (src) => {
  const f = new VideoFrame(src, {timestamp: 0});
  const buf = new Uint8Array(f.allocationSize({format: 'RGBA'}));
  await f.copyTo(buf, {format: 'RGBA'});
  f.close();
  return buf;
};
const WORKER = `onmessage = async (e) => {
  const f = new VideoFrame(e.data, {timestamp: 0});
  const buf = new Uint8Array(f.allocationSize({format: 'RGBA'}));
  await f.copyTo(buf, {format: 'RGBA'});
  f.close();
  let p = true;
  for (let i = 32; i < buf.length; i++) if (buf[i] !== buf[i - 32]) { p = false; break; }
  postMessage(p);
};`;
window.probe = async () => {
  const c = document.createElement('canvas'); c.width = W; c.height = H; draw(c);
  const oc = new OffscreenCanvas(W, H); draw(oc);
  const bitmap = await createImageBitmap(c);
  const r = {};
  r.getImageData = periodic(c.getContext('2d').getImageData(0, 0, W, H).data);
  r.canvas = periodic(await frameBytes(c));
  r.offscreen = periodic(await frameBytes(oc));
  r.bitmap = periodic(await frameBytes(bitmap));
  r.bitmapOfBitmap = periodic(await frameBytes(await createImageBitmap(bitmap)));
  r.transferred = periodic(await frameBytes(oc.transferToImageBitmap()));
  const w = new Worker(URL.createObjectURL(new Blob([WORKER])));
  const sent = await createImageBitmap(c);
  r.worker = await new Promise((done) => { w.onmessage = (e) => done(e.data); w.postMessage(sent, [sent]); });
  return r;
};
</script></body>"""


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(PAGE)


def probe(url, covered):
    from camoufox.sync_api import Camoufox

    with Camoufox(**launch_kwargs(os="windows", canvas_noise=covered, main_world_eval=True,
                                  i_know_what_im_doing=True)) as browser:
        page = browser.new_page()
        page.goto(url)
        return page.evaluate("mw:probe()")


def main() -> int:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    failures = []
    try:
        covered = probe(url, True)
        uncovered = probe(url, False)
    finally:
        server.shutdown()
    print(f"  covered:   {json.dumps(covered)}")
    print(f"  uncovered: {json.dumps(uncovered)}")

    if not covered.get("getImageData"):
        failures.append("covered getImageData is not the placeholder: the cover is off, so this guard checks nothing")
    for path, placeholder in covered.items():
        if not placeholder:
            failures.append(f"covered: a VideoFrame of {path} returned the drawing, where getImageData returns the placeholder")
    for path, placeholder in uncovered.items():
        if placeholder:
            failures.append(f"uncovered: {path} returned the placeholder, not the drawing")

    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print("PASS: covered, every VideoFrame of a canvas is the placeholder; uncovered, the drawing")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
