"""
Points and viewports reach as far as the claimed device's, and no farther.

Stock llvmpipe caps MAX_VIEWPORT_DIMS at its 16K surface size and points at
256 pixels; recorded Windows devices take a 32767 viewport and 1024-pixel
points. The getters report the claim either way, but on a host rendering
WebGL in software a point or viewport past llvmpipe's caps drew smaller than
on the claimed device. An occlusion query shows it without reading a pixel,
so the canvas cover does not hide it. The bundled llvmpipe (browser/mesa/,
llvmpipe-viewport-point-limits.patch) takes 32768 and 8191, and the browser
holds both to the identity's claim (Viewport clamps to maxViewportDim, the
translator clamps gl_PointSize).

Expected values are stock Firefox 159.0.1 on Windows (ANGLE D3D11, RTX 4090
reporting GTX 980), measured 2026-12-08 with the same probe.

    python browser/tests/playwright/patches/webgl-viewport-point-limits.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import check, launch_kwargs  # noqa: E402

GTX_980 = ("Google Inc. (NVIDIA)", "ANGLE (NVIDIA, NVIDIA GeForce GTX 980 Direct3D11 vs_5_0 ps_5_0), or similar")

PROBE_JS = r"""
async () => {
  const gl = document.createElement("canvas").getContext("webgl2");
  if (!gl) return JSON.stringify({ error: "no webgl2" });
  const out = {
    maxViewport: Array.from(gl.getParameter(gl.MAX_VIEWPORT_DIMS)),
    pointRange: Array.from(gl.getParameter(gl.ALIASED_POINT_SIZE_RANGE)),
    cases: {},
  };
  const sh = (ty, src) => { const s = gl.createShader(ty); gl.shaderSource(s, src); gl.compileShader(s); return s; };
  const prog = (vs) => {
    const p = gl.createProgram();
    gl.attachShader(p, sh(gl.VERTEX_SHADER, vs));
    gl.attachShader(p, sh(gl.FRAGMENT_SHADER, "#version 300 es\nprecision highp float;\nout vec4 o;\nvoid main(){ o = vec4(1); }\n"));
    gl.linkProgram(p);
    return p;
  };
  // One point at the framebuffer's centre, gl_PointSize from a uniform.
  const pointProg = prog("#version 300 es\nuniform float s;\nvoid main(){ gl_Position = vec4(0,0,0,1); gl_PointSize = s; }\n");
  // A quad from NDC (-1,-1) to (u,u).
  const quadProg = prog("#version 300 es\nuniform float u;\nvoid main(){ vec2 c = vec2(gl_VertexID & 1, gl_VertexID >> 1); gl_Position = vec4(mix(vec2(-1), vec2(u), c), 0, 1); }\n");

  const target = (size) => {
    const rb = gl.createRenderbuffer();
    gl.bindRenderbuffer(gl.RENDERBUFFER, rb);
    gl.renderbufferStorage(gl.RENDERBUFFER, gl.RGBA8, size, size);
    const fb = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
    gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.RENDERBUFFER, rb);
    return gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;
  };
  // Whether the draw covers pixel (x, y), by occlusion query: no pixel is read back.
  const pending = [];
  const covered = (name, x, y, draw) => {
    gl.enable(gl.SCISSOR_TEST);
    gl.scissor(x, y, 1, 1);
    const q = gl.createQuery();
    gl.beginQuery(gl.ANY_SAMPLES_PASSED, q);
    draw();
    gl.endQuery(gl.ANY_SAMPLES_PASSED);
    gl.disable(gl.SCISSOR_TEST);
    pending.push([name, q]);
  };

  // Points: a 2048 square, centre 1024. Pixel centres at offset d + 0.5.
  out.pointTarget = target(2048);
  gl.viewport(0, 0, 2048, 2048);
  gl.useProgram(pointProg);
  const point = (size) => () => { gl.uniform1f(gl.getUniformLocation(pointProg, "s"), size); gl.drawArrays(gl.POINTS, 0, 1); };
  covered("point1000_at450", 1024 + 450, 1024, point(1000));   // 1000 > 2*450.5: covered at the claim
  covered("point1000_at510", 1024 + 510, 1024, point(1000));   // outside 500: not
  covered("point2000_at500", 1024 + 500, 1024, point(2000));   // clamped to 1024: covered (512)
  covered("point2000_at520", 1024 + 520, 1024, point(2000));   // clamped to 1024: not (would be at 2000)
  covered("point200_at90", 1024 + 90, 1024, point(200));       // control below every cap

  // Viewport: a 64 square. The quad's right edge lands at pixel 48 when the
  // viewport is V wide: u = -1 + 2*48/V.
  out.viewportTarget = target(64);
  gl.useProgram(quadProg);
  const quad = (v, edge) => () => {
    gl.viewport(0, 0, v, v);
    gl.uniform1f(gl.getUniformLocation(quadProg, "u"), -1 + 2 * edge / v);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  };
  covered("vp30000_at40", 40, 40, quad(30000, 48));            // honoured 30000: covered; at 16384: edge 26, not
  covered("vp30000_at50", 50, 50, quad(30000, 48));            // past the edge: not
  // 40000 is past the claim (32767): the quad sized for 32767 ends at 48,
  // sized for 40000 it ends at 48 * 32767 / 40000 = 39.3.
  covered("vp40000_at44", 44, 44, quad(40000, 48 * 40000 / 32767)); // clamped to 32767: edge 48, covered
  covered("vp40000_at52", 52, 52, quad(40000, 48 * 40000 / 32767)); // unclamped: edge 58.6, covered; clamped: not
  covered("vp1000_at40", 40, 40, quad(1000, 48));              // control
  gl.viewport(0, 0, 64, 64);
  out.viewportAfter = Array.from(gl.getParameter(gl.VIEWPORT));

  for (let i = 0; i < 600; i++) {
    if (pending.every(([, q]) => gl.getQueryParameter(q, gl.QUERY_RESULT_AVAILABLE))) break;
    await new Promise((r) => setTimeout(r, 10));
  }
  for (const [name, q] of pending) {
    out.cases[name] = gl.getQueryParameter(q, gl.QUERY_RESULT_AVAILABLE) ? !!gl.getQueryParameter(q, gl.QUERY_RESULT) : null;
  }
  out.error = gl.getError();
  return JSON.stringify(out);
}
"""

# Stock Windows: every case, whether the draw covered that pixel.
EXPECTED_WINDOWS = {
    "point1000_at450": True,
    "point1000_at510": False,
    "point2000_at500": True,
    "point2000_at520": False,
    "point200_at90": True,
    "vp30000_at40": True,
    "vp30000_at50": False,
    "vp40000_at44": True,
    "vp40000_at52": False,
    "vp1000_at40": True,
}


def evaluate(js: str, **identity) -> dict:
    from camoufox.sync_api import Camoufox

    kwargs = launch_kwargs(main_world_eval=True, i_know_what_im_doing=True, **identity)
    with Camoufox(**kwargs) as browser:
        page = browser.new_page()
        page.goto("about:blank")
        return json.loads(page.evaluate(f"mw:({js.strip()})()"))


def main() -> int:
    failures = []

    print("  Windows identity (GTX 980):")
    got = evaluate(PROBE_JS, os="windows", webgl_config=GTX_980)
    check(failures, "MAX_VIEWPORT_DIMS claimed", got.get("maxViewport"), [32767, 32767])
    check(failures, "ALIASED_POINT_SIZE_RANGE claimed", got.get("pointRange"), [1, 1024])
    check(failures, "render targets complete", [got.get("pointTarget"), got.get("viewportTarget")], [True, True])
    for name, want in EXPECTED_WINDOWS.items():
        check(failures, f"{name}: covered as on stock Windows", got.get("cases", {}).get(name), want)
    check(failures, "no GL error", got.get("error"), 0)

    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print("PASS: points and viewports reach as far as the claimed device's")
    return 0


if __name__ == "__main__":
    sys.exit(main())
