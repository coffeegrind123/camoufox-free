"""
A Windows identity's WebGL answers as ANGLE does where no pixel is read.

webgl-validate-claimed-limits.patch lowers the host's limits to the claim; a
claim above the host stayed the host's, and some of ANGLE's behaviour is not a
limit at all. A page reads these without a pixel, so the canvas cover does
not hide them. webgl-validate-emulated-limits.patch answers them as the
claimed device does, measured on stock Firefox 159 on Windows (ANGLE, D3D11):

  * multisampling: every renderable format lists [MAX_SAMPLES, ..., 2, 1], a
    request is allocated as the next power of two (3 -> 4) and read back so
    (RENDERBUFFER_SAMPLES, getParameter(SAMPLES)), and up to MAX_SAMPLES is
    accepted. llvmpipe lists [4], allocates 4 for 1, 2 and 3, and refused 8;
  * transform feedback: ANGLE refuses to capture an array, and one varying
    past MAX_TRANSFORM_FEEDBACK_SEPARATE_COMPONENTS, with its own log text;
  * uniform blocks: more than MAX_COMBINED_UNIFORM_BLOCKS across both stages
    fails to link, with ANGLE's log.

The identity is a recorded Radeon R9 200 draw whose limits sit below a
llvmpipe host's (2 separate components; 22 combined blocks beside 12 vertex
and 11 fragment), so each check one past a claim fails only if the claim is
enforced, and each check at a claim passes only if nothing is over-enforced.

    python browser/tests/playwright/patches/webgl-emulated-limits.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import check, launch_kwargs  # noqa: E402

RADEON_R9 = ("Google Inc. (AMD)", "ANGLE (AMD, Radeon R9 200 Series Direct3D11 vs_5_0 ps_5_0), or similar")
SEEDS = range(400)

# GLenums of the limits the draw is chosen by.
MAX_COMBINED_UNIFORM_BLOCKS = "35374"
MAX_VERTEX_UNIFORM_BLOCKS = "35371"
MAX_FRAGMENT_UNIFORM_BLOCKS = "35373"
MAX_TF_SEPARATE_COMPONENTS = "35968"

# ANGLE names a varying by the name Firefox's translator gave it, as stock
# Windows prints it: "v" hashes to this.
MAPPED_V = "webgl_cc4b575f1e53d03d"

INVALID_OPERATION = 0x0502
FRAMEBUFFER_COMPLETE = 0x8CD5
FRAMEBUFFER_INCOMPLETE_MULTISAMPLE = 0x8D56

PAGE_JS = r"""() => {
  const gl = document.createElement('canvas').getContext('webgl2');
  const out = {};
  const err = () => gl.getError();
  err();

  const max = gl.getParameter(gl.MAX_SAMPLES);
  out.maxSamples = max;
  out.formatSamples = {};
  for (const f of ['RGBA8', 'RGB565', 'DEPTH24_STENCIL8', 'RGBA8UI']) {
    out.formatSamples[f] = Array.from(gl.getInternalformatParameter(gl.RENDERBUFFER, gl[f], gl.SAMPLES) || []);
  }
  const storage = (n, format) => {
    const rb = gl.createRenderbuffer();
    gl.bindRenderbuffer(gl.RENDERBUFFER, rb);
    gl.renderbufferStorageMultisample(gl.RENDERBUFFER, n, format, 4, 4);
    return rb;
  };
  out.storage = {};
  for (const n of [1, 2, 3, 5, max, max + 1]) {
    const rb = storage(n, gl.RGBA8);
    const error = err();
    const got = gl.getRenderbufferParameter(gl.RENDERBUFFER, gl.RENDERBUFFER_SAMPLES);
    const fb = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
    gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.RENDERBUFFER, rb);
    const status = gl.checkFramebufferStatus(gl.FRAMEBUFFER);
    out.storage[n] = {error, got, status, samples: gl.getParameter(gl.SAMPLES)};
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  }
  const pair = (color, depth) => {
    const fb = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
    gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.RENDERBUFFER, storage(color, gl.RGBA8));
    gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_STENCIL_ATTACHMENT, gl.RENDERBUFFER,
                               storage(depth, gl.DEPTH24_STENCIL8));
    const status = gl.checkFramebufferStatus(gl.FRAMEBUFFER);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    return status;
  };
  out.pairs = {'3,4': pair(3, 4), [`${max - 1},${max}`]: pair(max - 1, max), [`${max},${max}`]: pair(max, max)};
  err();

  const link = (vs, fs, tf, mode) => {
    const shader = (type, src) => {
      const s = gl.createShader(type);
      gl.shaderSource(s, src);
      gl.compileShader(s);
      return s;
    };
    const p = gl.createProgram();
    gl.attachShader(p, shader(gl.VERTEX_SHADER, vs));
    gl.attachShader(p, shader(gl.FRAGMENT_SHADER, fs || '#version 300 es\nprecision mediump float; out vec4 o; void main(){ o = vec4(1); }'));
    if (tf) gl.transformFeedbackVaryings(p, tf, mode);
    gl.linkProgram(p);
    return {linked: gl.getProgramParameter(p, gl.LINK_STATUS), log: gl.getProgramInfoLog(p)};
  };

  const separate = gl.getParameter(gl.MAX_TRANSFORM_FEEDBACK_SEPARATE_COMPONENTS);
  out.separate = separate;
  const vecOf = (n) => n === 1 ? 'float' : `vec${n}`;
  const fill = (n) => n === 1 ? '1.0' : `${vecOf(n)}(1)`;
  const capture = (n) => link(
      `#version 300 es\nout ${vecOf(n)} v;\nvoid main(){ v = ${fill(n)}; gl_Position = vec4(0); }`,
      null, ['v'], gl.SEPARATE_ATTRIBS);
  out.tfAtClaim = capture(separate);
  out.tfPastClaim = capture(separate + 1);
  out.tfArray = link(
      '#version 300 es\nout vec4 a[1];\nvoid main(){ a[0] = vec4(1); gl_Position = vec4(0); }',
      null, ['a'], gl.INTERLEAVED_ATTRIBS);

  const blocks = (nv, nf) => {
    let vd = '', vb = 'vec4(0)', fd = '', fb = 'vec4(0)';
    for (let i = 0; i < nv; i++) { vd += `uniform V${i} { vec4 x${i}; };\n`; vb += ` + x${i}`; }
    for (let i = 0; i < nf; i++) { fd += `uniform F${i} { vec4 y${i}; };\n`; fb += ` + y${i}`; }
    return link(`#version 300 es\n${vd}void main(){ gl_Position = ${vb}; }`,
                `#version 300 es\nprecision mediump float;\n${fd}out vec4 o;\nvoid main(){ o = ${fb}; }`);
  };
  const combined = gl.getParameter(gl.MAX_COMBINED_UNIFORM_BLOCKS);
  const vertex = gl.getParameter(gl.MAX_VERTEX_UNIFORM_BLOCKS);
  out.blockClaims = [combined, vertex, gl.getParameter(gl.MAX_FRAGMENT_UNIFORM_BLOCKS)];
  out.blocksAtClaim = blocks(vertex, combined - vertex);
  out.blocksPastClaim = blocks(vertex, combined - vertex + 1);
  out.errors = err();
  return JSON.stringify(out);
}"""


def identity_config() -> dict:
    """A recorded draw of the Radeon R9 200 whose combined uniform blocks fall
    below its per-stage sum, as the launcher would draw it."""
    from camoufox.webgl import webgl_for_gpu

    for seed in SEEDS:
        device = webgl_for_gpu("win", *RADEON_R9, seed=seed)
        limits = device.get("webGl2:parameters") or {}
        if not limits:
            continue
        per_stage = limits.get(MAX_VERTEX_UNIFORM_BLOCKS, 0) + limits.get(MAX_FRAGMENT_UNIFORM_BLOCKS, 0)
        if limits.get(MAX_COMBINED_UNIFORM_BLOCKS, per_stage) < per_stage and limits.get(MAX_TF_SEPARATE_COMPONENTS, 99) < 4:
            device.pop("webGl2Enabled", None)
            print(f"  seed {seed}: combined {limits[MAX_COMBINED_UNIFORM_BLOCKS]} < {per_stage} per stage,"
                  f" {limits[MAX_TF_SEPARATE_COMPONENTS]} separate components")
            return device
    raise SystemExit(f"FAIL: no draw of {RADEON_R9[1]} in seeds {SEEDS.start}-{SEEDS.stop - 1} claims fewer"
                     " combined uniform blocks than its stages: the record changed, pick another device")


def main() -> int:
    from camoufox.sync_api import Camoufox

    failures = []
    config = identity_config()
    kwargs = launch_kwargs(main_world_eval=True, i_know_what_im_doing=True, os="windows", config=config)
    with Camoufox(**kwargs) as browser:
        page = browser.new_page()
        page.goto("about:blank")
        got = json.loads(page.evaluate(f"mw:({PAGE_JS})()"))

    print("  multisampling:")
    top = got["maxSamples"]
    powers = [top >> i for i in range(top.bit_length())]
    for name, listed in got["formatSamples"].items():
        check(failures, f"getInternalformatParameter({name}, SAMPLES)", listed, powers)
    want_count = {1: 1, 2: 2, 3: 4, 5: 8 if top >= 8 else None, top: top}
    for n, row in got["storage"].items():
        n = int(n)
        if n > top:
            check(failures, f"{n} samples, one past MAX_SAMPLES {top}, is refused", row["error"], INVALID_OPERATION)
            continue
        if want_count.get(n) is None:
            continue
        check(failures, f"{n} samples: no error", row["error"], 0)
        check(failures, f"{n} samples: RENDERBUFFER_SAMPLES", row["got"], want_count[n])
        check(failures, f"{n} samples: framebuffer complete", row["status"], FRAMEBUFFER_COMPLETE)
        check(failures, f"{n} samples: getParameter(SAMPLES)", row["samples"], want_count[n])
    for pair, status in got["pairs"].items():
        color, depth = pair.split(",")
        want = FRAMEBUFFER_COMPLETE if color == depth else FRAMEBUFFER_INCOMPLETE_MULTISAMPLE
        check(failures, f"color {color} + depth {depth} samples: status", status, want)

    print("  transform feedback:")
    separate = got["separate"]
    check(failures, f"a {separate}-component separate varying links", got["tfAtClaim"]["linked"], True)
    check(failures, f"a {separate + 1}-component separate varying does not link", got["tfPastClaim"]["linked"], False)
    check(failures, "its log is ANGLE's", got["tfPastClaim"]["log"],
          f"Transform feedback varying {MAPPED_V} components ({separate + 1}) exceed the maximum separate components"
          f" ({separate}).\n")
    check(failures, "capturing a one-element array does not link", got["tfArray"]["linked"], False)
    check(failures, "its log is ANGLE's", got["tfArray"]["log"], "Capture of arrays is undefined and not supported.\n")

    print("  uniform blocks:")
    combined, vertex, fragment = got["blockClaims"]
    check(failures, f"{vertex} vertex + {combined - vertex} fragment blocks link (combined {combined})",
          got["blocksAtClaim"]["linked"], True)
    check(failures, f"{vertex} vertex + {combined - vertex + 1} fragment blocks do not link",
          got["blocksPastClaim"]["linked"], False)
    check(failures, "its log is ANGLE's", got["blocksPastClaim"]["log"],
          f"The sum of the number of active uniform blocks exceeds MAX_COMBINED_UNIFORM_BLOCKS ({combined}).\n")
    check(failures, "no GL error was left behind", got["errors"], 0)

    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print("PASS: a Windows identity's sample counts, transform feedback and uniform blocks answer as ANGLE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
