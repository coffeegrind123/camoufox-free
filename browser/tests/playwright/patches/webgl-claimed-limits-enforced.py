"""
A page cannot use more of WebGL than the identity claims.

The getters answer from the identity's tables, but stock validates every call
against the host's GL: an identity whose device has lower limits than the
host could allocate, link and draw past them (a context claiming 1024 vertex
uniform vectors linked a 1025-vector shader). webgl-validate-claimed-limits.patch
sends the claimed limits with the context's creation and clamps the host's to
them, as resistFingerprinting does with fixed values; ANGLE's translator then
enforces the shader limits and point size.

The Linux identity names a recorded Intel HD device whose limits sit below a
software or desktop GL host's (MAX_TEXTURE_SIZE 4096, 4 samples, uniform buffer
offset alignment 32), so each check one past the claim fails only if the claim
is enforced. A Windows identity gets WEBGL_provoking_vertex, which every
recorded Windows device lists and stock Linux Firefox hides as a policy choice:
it must work, not only be listed.

    python browser/tests/playwright/patches/webgl-claimed-limits-enforced.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import check, launch_kwargs  # noqa: E402

INTEL_HD = ("Intel Open Source Technology Center", "Intel(R) HD Graphics, or similar")

INVALID_VALUE = 0x0501
INVALID_OPERATION = 0x0502

LIMITS_JS = r"""() => {
  const gl = document.createElement('canvas').getContext('webgl2');
  const out = {};
  const err = () => gl.getError();
  err();

  const size = gl.getParameter(gl.MAX_TEXTURE_SIZE);
  const tex = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, tex);
  gl.texStorage2D(gl.TEXTURE_2D, 1, gl.R8, size + 1, 1);
  out.texture = [size, err()];

  const rbSize = gl.getParameter(gl.MAX_RENDERBUFFER_SIZE);
  const rb = gl.createRenderbuffer();
  gl.bindRenderbuffer(gl.RENDERBUFFER, rb);
  gl.renderbufferStorage(gl.RENDERBUFFER, gl.RGBA8, rbSize + 1, 1);
  out.renderbuffer = [rbSize, err()];

  const layers = gl.getParameter(gl.MAX_ARRAY_TEXTURE_LAYERS);
  const arr = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D_ARRAY, arr);
  gl.texStorage3D(gl.TEXTURE_2D_ARRAY, 1, gl.R8, 1, 1, layers + 1);
  out.arrayLayers = [layers, err()];

  const samples = gl.getParameter(gl.MAX_SAMPLES);
  const ms = gl.createRenderbuffer();
  gl.bindRenderbuffer(gl.RENDERBUFFER, ms);
  gl.renderbufferStorageMultisample(gl.RENDERBUFFER, samples + 1, gl.RGBA8, 4, 4);
  out.samples = [samples, err()];
  out.formatSamples = Array.from(
      gl.getInternalformatParameter(gl.RENDERBUFFER, gl.RGBA8, gl.SAMPLES) || []);

  const align = gl.getParameter(gl.UNIFORM_BUFFER_OFFSET_ALIGNMENT);
  const ubo = gl.createBuffer();
  gl.bindBuffer(gl.UNIFORM_BUFFER, ubo);
  gl.bufferData(gl.UNIFORM_BUFFER, 4 * align, gl.STATIC_DRAW);
  err();
  gl.bindBufferRange(gl.UNIFORM_BUFFER, 0, ubo, align / 2, 16);
  out.alignment = [align, err()];

  const link = (vs) => {
    const v = gl.createShader(gl.VERTEX_SHADER);
    gl.shaderSource(v, vs);
    gl.compileShader(v);
    const f = gl.createShader(gl.FRAGMENT_SHADER);
    gl.shaderSource(f, '#version 300 es\nprecision mediump float; out vec4 o; void main(){ o = vec4(1); }');
    gl.compileShader(f);
    const p = gl.createProgram();
    gl.attachShader(p, v);
    gl.attachShader(p, f);
    gl.linkProgram(p);
    return gl.getProgramParameter(p, gl.LINK_STATUS);
  };
  // One past the claim: `claimed` array vectors plus the index uniform.
  const vectors = gl.getParameter(gl.MAX_VERTEX_UNIFORM_VECTORS);
  out.vertexUniformVectors = [vectors, link(
      `#version 300 es\nuniform vec4 u[${vectors}]; uniform int i;\nvoid main(){ gl_Position = u[i]; }`)];

  const blocks = gl.getParameter(gl.MAX_VERTEX_UNIFORM_BLOCKS);
  let decl = '', sum = 'vec4(0)';
  for (let b = 0; b <= blocks; b++) {
    decl += `uniform B${b} { vec4 v${b}; };\n`;
    sum += ` + v${b}`;
  }
  out.vertexUniformBlocks = [blocks, link(
      `#version 300 es\n${decl}void main(){ gl_Position = ${sum}; }`)];
  return JSON.stringify(out);
}"""

PROVOKING_JS = r"""() => {
  const gl = document.createElement('canvas').getContext('webgl2');
  const listed = gl.getSupportedExtensions().includes('WEBGL_provoking_vertex');
  const ext = gl.getExtension('WEBGL_provoking_vertex');
  gl.getError();
  if (!ext) return JSON.stringify({listed, enabled: false});
  ext.provokingVertexWEBGL(ext.FIRST_VERTEX_CONVENTION_WEBGL);
  const error = gl.getError();
  const mode = gl.getParameter(ext.PROVOKING_VERTEX_WEBGL);
  return JSON.stringify({listed, enabled: true, error,
                         first: mode === ext.FIRST_VERTEX_CONVENTION_WEBGL});
}"""


def evaluate(js: str, **identity) -> dict:
    from camoufox.sync_api import Camoufox

    kwargs = launch_kwargs(main_world_eval=True, i_know_what_im_doing=True, **identity)
    with Camoufox(**kwargs) as browser:
        page = browser.new_page()
        page.goto("about:blank")
        return json.loads(page.evaluate(f"mw:({js})()"))


def main() -> int:
    failures = []

    print("  Linux identity on a recorded Intel HD device:")
    got = evaluate(LIMITS_JS, os="linux", webgl_config=INTEL_HD)
    for name in ("texture", "renderbuffer", "arrayLayers"):
        claimed, error = got[name]
        check(failures, f"{name}: one past the claimed {claimed} is refused", error, INVALID_VALUE)
    claimed, error = got["samples"]
    check(failures, f"samples: one past the claimed {claimed} is refused", error, INVALID_OPERATION)
    check(failures, f"getInternalformatParameter(SAMPLES) {got['formatSamples']} stops at {claimed}",
          max(got["formatSamples"] or [0]) <= claimed, True)
    claimed, error = got["alignment"]
    check(failures, f"a uniform buffer bound at half the claimed alignment {claimed} is refused",
          error, INVALID_VALUE)
    for name in ("vertexUniformVectors", "vertexUniformBlocks"):
        claimed, linked = got[name]
        check(failures, f"{name}: a shader one past the claimed {claimed} does not link", linked, False)

    print("  Windows identity:")
    got = evaluate(PROVOKING_JS, os="windows")
    check(failures, "WEBGL_provoking_vertex is listed", got["listed"], True)
    check(failures, "getExtension('WEBGL_provoking_vertex') returns it", got["enabled"], True)
    if got["enabled"]:
        check(failures, "provokingVertexWEBGL(FIRST) raises no error", got["error"], 0)
        check(failures, "PROVOKING_VERTEX_WEBGL reads back FIRST", got["first"], True)

    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print("PASS: the claimed WebGL limits are enforced, and Windows' provoking vertex works")
    return 0


if __name__ == "__main__":
    sys.exit(main())
