"""
A Windows identity's failed links read as ANGLE's.

Every Windows Firefox links WebGL programs through ANGLE, whose front end
refuses some programs with its own log before any driver sees them; on
another host the driver links them, or refuses them in its own words (Mesa's
"error: ..."), and getProgramInfoLog() names the host.
webgl-validate-links-as-angle.patch runs ANGLE's link checks, in ANGLE's
order and words, before the host's driver for a Windows identity.

A Linux identity's sampler limit is held to its claim too, in the words of
Mesa's linker (llvmpipe takes 32 samplers a stage; the Intel HD claims 16).

Varying packing is ANGLE's too: captured and read varyings and active
built-ins share MAX_VARYING_VECTORS rows (30 vec4 and gl_PointSize do not
fit), in ANGLE's order, which is MSVC's std::sort.

The corpus is one program per check a page can reach (attributes, samplers,
uniform blocks, names, transform feedback) plus the ones Firefox already words
the same everywhere. EXPECTED is stock Firefox 159.0.1 on Windows (ANGLE,
D3D11, sanitized as a GTX 980), measured 2026-12-02; the identity claims that
GPU, so every limit a log quotes is the same. One case is left out: more
interleaved transform-feedback components than a llvmpipe host takes (64)
but fewer than the claim (120) is refused by the host's driver first.

    python browser/tests/playwright/patches/webgl-links-as-angle.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import check, launch_kwargs  # noqa: E402

INTEL_HD = ("Intel Open Source Technology Center", "Intel(R) HD Graphics, or similar")

# One sampler past the claimed MAX_TEXTURE_IMAGE_UNITS in a fragment shader.
SAMPLERS_JS = r"""() => {
  const gl = document.createElement("canvas").getContext("webgl2");
  const n = gl.getParameter(gl.MAX_TEXTURE_IMAGE_UNITS) + 1;
  const shader = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); return s; };
  const p = gl.createProgram();
  gl.attachShader(p, shader(gl.VERTEX_SHADER, "#version 300 es\nvoid main(){ gl_Position = vec4(0); }\n"));
  gl.attachShader(p, shader(gl.FRAGMENT_SHADER, `#version 300 es\nprecision highp float;\nuniform sampler2D s[${n}];\nout vec4 o;\nvoid main(){ o = texture(s[0], vec2(0)) + texture(s[${n - 1}], vec2(0)); }\n`));
  gl.linkProgram(p);
  return JSON.stringify({units: n - 1, linked: gl.getProgramParameter(p, gl.LINK_STATUS), log: gl.getProgramInfoLog(p)});
}"""

GTX_980 = ("Google Inc. (NVIDIA)", "ANGLE (NVIDIA, NVIDIA GeForce GTX 980 Direct3D11 vs_5_0 ps_5_0), or similar")

PAGE_JS = r"""() => {
const V3 = "#version 300 es\n";
const FS3 = V3 + "precision highp float;\nout vec4 o;\nvoid main(){ o = vec4(1); }\n";
const VS3 = V3 + "void main(){ gl_Position = vec4(0); }\n";
const FS1 = "precision mediump float;\nvoid main(){ gl_FragColor = vec4(1); }\n";

function vecs(n, decl, use) {
  let d = "", u = "";
  for (let i = 0; i < n; i++) { d += decl(i); u += use(i); }
  return [d, u];
}

const CASES = {
  // --- attributes ---
  attribAlias: { v: 2, vs: V3 + "in vec4 a; in vec4 b;\nvoid main(){ gl_Position = a + b; }\n", fs: FS3,
                 bind: [["a", 0], ["b", 0]] },
  attribMatrixAlias: { v: 2, vs: V3 + "in mat4 m; in vec4 b;\nvoid main(){ gl_Position = m * b; }\n", fs: FS3,
                       bind: [["m", 0], ["b", 2]] },
  attribMatrixTooBig: { v: 2, vs: V3 + "in mat4 m;\nvoid main(){ gl_Position = m[0]; }\n", fs: FS3,
                        bindMax: ["m", -2] },
  attribLayoutAlias: { v: 2, vs: V3 + "layout(location=1) in vec4 a; layout(location=1) in vec4 b;\nvoid main(){ gl_Position = a + b; }\n", fs: FS3 },
  attribTooMany: { v: 2, gen: (gl) => {
      const n = gl.getParameter(gl.MAX_VERTEX_ATTRIBS) + 1;
      const [d, u] = vecs(n, (i) => `in float a${i};\n`, (i) => `+a${i}`);
      return [V3 + d + `void main(){ gl_Position = vec4(0.0${u}); }\n`, FS3]; } },
  attribTooManyWebgl1: { v: 1, gen: (gl) => {
      const n = gl.getParameter(gl.MAX_VERTEX_ATTRIBS) + 1;
      const [d, u] = vecs(n, (i) => `attribute float a${i};\n`, (i) => `+a${i}`);
      return [d + `void main(){ gl_Position = vec4(0.0${u}); }\n`, FS1]; } },
  // --- varyings ---
  varyingTypeMismatch: { v: 2, vs: V3 + "out vec3 x;\nvoid main(){ x = vec3(1); gl_Position = vec4(0); }\n",
                         fs: V3 + "precision highp float;\nin vec4 x; out vec4 o;\nvoid main(){ o = x; }\n" },
  varyingInterpMismatch: { v: 2, vs: V3 + "flat out vec4 x;\nvoid main(){ x = vec4(1); gl_Position = vec4(0); }\n",
                           fs: V3 + "precision highp float;\nsmooth in vec4 x; out vec4 o;\nvoid main(){ o = x; }\n" },
  varyingMissingInVs: { v: 2, vs: VS3, fs: V3 + "precision highp float;\nin vec4 x; out vec4 o;\nvoid main(){ o = x; }\n" },
  varyingMissingUnused: { v: 2, vs: VS3, fs: V3 + "precision highp float;\nin vec4 x; out vec4 o;\nvoid main(){ o = vec4(1); }\n" },
  varyingPrecisionMismatch: { v: 2, vs: V3 + "out highp vec4 x;\nvoid main(){ x = vec4(1); gl_Position = vec4(0); }\n",
                              fs: V3 + "precision highp float;\nin mediump vec4 x; out vec4 o;\nvoid main(){ o = x; }\n" },
  varyingLayoutMismatch: { v: 2, vs: V3 + "layout(location=0) out vec4 x;\nvoid main(){ x = vec4(1); gl_Position = vec4(0); }\n",
                           fs: V3 + "precision highp float;\nlayout(location=1) in vec4 x; out vec4 o;\nvoid main(){ o = x; }\n" },
  varyingPackingOver: { v: 2, gen: (gl) => {
      const n = gl.getParameter(gl.MAX_VARYING_VECTORS) + 1;
      const [d, u] = vecs(n, (i) => `out vec4 v${i};\n`, (i) => `v${i}=vec4(${i});`);
      const [fd, fu] = vecs(n, (i) => `in vec4 v${i};\n`, (i) => `+v${i}`);
      return [V3 + d + `void main(){ ${u} gl_Position = vec4(0); }\n`,
              V3 + "precision highp float;\n" + fd + `out vec4 o;\nvoid main(){ o = vec4(0)${fu}; }\n`]; } },
  varyingPackingOverWebgl1: { v: 1, gen: (gl) => {
      const n = gl.getParameter(gl.MAX_VARYING_VECTORS) + 1;
      const [d, u] = vecs(n, (i) => `varying vec4 v${i};\n`, (i) => `v${i}=vec4(${i});`);
      const [, fu] = vecs(n, () => "", (i) => `+v${i}`);
      return [d + `void main(){ ${u} gl_Position = vec4(0); }\n`,
              "precision mediump float;\n" + d + `void main(){ gl_FragColor = vec4(0)${fu}; }\n`]; } },
  varyingStructMismatch: { v: 2, vs: V3 + "struct S { vec4 a; };\nout S s;\nvoid main(){ s.a = vec4(1); gl_Position = vec4(0); }\n",
                           fs: V3 + "precision highp float;\nstruct S { vec4 b; };\nin S s; out vec4 o;\nvoid main(){ o = s.b; }\n" },
  varyingArraySizeMismatch: { v: 2, vs: V3 + "out vec4 x[2];\nvoid main(){ x[0] = vec4(1); x[1] = vec4(0); gl_Position = vec4(0); }\n",
                              fs: V3 + "precision highp float;\nin vec4 x[3]; out vec4 o;\nvoid main(){ o = x[0]; }\n" },
  invariantFragCoord: { v: 1, vs: "void main(){ gl_Position = vec4(0); }\n",
                        fs: "precision mediump float;\ninvariant gl_FragCoord;\nvoid main(){ gl_FragColor = gl_FragCoord; }\n" },
  invariantMismatch3: { v: 2, vs: V3 + "invariant out vec4 x;\nvoid main(){ x = vec4(1); gl_Position = vec4(0); }\n",
                        fs: V3 + "precision highp float;\nin vec4 x; out vec4 o;\nvoid main(){ o = x; }\n" },
  // --- uniforms and blocks ---
  uniformTypeMismatch: { v: 2, vs: V3 + "uniform vec4 u;\nvoid main(){ gl_Position = u; }\n",
                         fs: V3 + "precision highp float;\nuniform vec3 u; out vec4 o;\nvoid main(){ o = vec4(u, 1); }\n" },
  uniformPrecisionMismatch: { v: 2, vs: V3 + "uniform highp vec4 u;\nvoid main(){ gl_Position = u; }\n",
                              fs: V3 + "precision highp float;\nuniform mediump vec4 u; out vec4 o;\nvoid main(){ o = u; }\n" },
  uniformAttribName: { v: 2, vs: V3 + "in vec4 x;\nvoid main(){ gl_Position = x; }\n",
                       fs: V3 + "precision highp float;\nuniform vec4 x; out vec4 o;\nvoid main(){ o = x; }\n" },
  blockMismatch: { v: 2, vs: V3 + "uniform B { vec4 a; };\nvoid main(){ gl_Position = a; }\n",
                   fs: V3 + "precision highp float;\nuniform B { vec4 a; vec4 b; };\nout vec4 o;\nvoid main(){ o = a + b; }\n" },
  blockLayoutMismatch: { v: 2, vs: V3 + "layout(std140) uniform B { vec4 a; };\nvoid main(){ gl_Position = a; }\n",
                         fs: V3 + "precision highp float;\nlayout(shared) uniform B { vec4 a; };\nout vec4 o;\nvoid main(){ o = a; }\n" },
  blockFieldUniformName: { v: 2, vs: V3 + "uniform B { vec4 a; };\nvoid main(){ gl_Position = a; }\n",
                           fs: V3 + "precision highp float;\nuniform vec4 a; out vec4 o;\nvoid main(){ o = a; }\n" },
  blockAmbiguousField: { v: 2, vs: V3 + "uniform B { vec4 a; };\nvoid main(){ gl_Position = a; }\n",
                         fs: V3 + "precision highp float;\nuniform C { vec4 a; };\nout vec4 o;\nvoid main(){ o = a; }\n" },
  uniformVectorsOver: { v: 2, gen: (gl) => {
      const n = gl.getParameter(gl.MAX_VERTEX_UNIFORM_VECTORS);
      return [V3 + `uniform vec4 u[${n}];\nuniform int i;\nvoid main(){ gl_Position = u[i]; }\n`, FS3]; } },
  samplersOver: { v: 2, gen: (gl) => {
      const n = gl.getParameter(gl.MAX_TEXTURE_IMAGE_UNITS) + 1;
      return [VS3, V3 + `precision highp float;\nuniform sampler2D s[${n}];\nuniform int i; out vec4 o;\nvoid main(){ o = texture(s[0], vec2(0)) + texture(s[${n - 1}], vec2(0)); }\n`]; } },
  combinedSamplersOver: { v: 2, gen: (gl) => {
      const nv = gl.getParameter(gl.MAX_VERTEX_TEXTURE_IMAGE_UNITS);
      const nf = gl.getParameter(gl.MAX_TEXTURE_IMAGE_UNITS);
      const nc = gl.getParameter(gl.MAX_COMBINED_TEXTURE_IMAGE_UNITS);
      const fv = Math.max(1, nc - nv + 1 > nf ? nf : nc - nv + 1);
      return [V3 + `uniform sampler2D sv[${nv}];\nvoid main(){ gl_Position = texture(sv[0], vec2(0)) + texture(sv[${nv - 1}], vec2(0)); }\n`,
              V3 + `precision highp float;\nuniform sampler2D sf[${fv}];\nout vec4 o;\nvoid main(){ o = texture(sf[0], vec2(0)) + texture(sf[${fv - 1}], vec2(0)); }\n`]; } },
  // --- fragment outputs ---
  outputLocationAlias: { v: 2, vs: VS3, fs: V3 + "precision highp float;\nlayout(location=0) out vec4 a; layout(location=0) out vec4 b;\nvoid main(){ a = vec4(1); b = vec4(0); }\n" },
  outputMissingLocation: { v: 2, vs: VS3, fs: V3 + "precision highp float;\nout vec4 a; out vec4 b;\nvoid main(){ a = vec4(1); b = vec4(0); }\n" },
  outputArrayTooBig: { v: 2, gen: (gl) => {
      const n = gl.getParameter(gl.MAX_DRAW_BUFFERS);
      return [VS3, V3 + `precision highp float;\nlayout(location=1) out vec4 a[${n}];\nvoid main(){ a[0] = vec4(1); }\n`]; } },
  // --- transform feedback ---
  tfMissing: { v: 2, vs: VS3, fs: FS3, tf: [["nope"], "INTERLEAVED_ATTRIBS"] },
  tfDuplicate: { v: 2, vs: V3 + "out vec4 v;\nvoid main(){ v = vec4(1); gl_Position = vec4(0); }\n", fs: FS3,
                 tf: [["v", "v"], "INTERLEAVED_ATTRIBS"] },
  tfStruct: { v: 2, vs: V3 + "struct S { vec4 a; };\nout S s;\nvoid main(){ s.a = vec4(1); gl_Position = vec4(0); }\n", fs: FS3,
              tf: [["s"], "INTERLEAVED_ATTRIBS"] },
  tfStructField: { v: 2, vs: V3 + "struct S { vec4 a; };\nout S s;\nvoid main(){ s.a = vec4(1); gl_Position = vec4(0); }\n", fs: FS3,
                   tf: [["s.a"], "INTERLEAVED_ATTRIBS"] },
  tfArrayElement: { v: 2, vs: V3 + "out vec4 a[2];\nvoid main(){ a[0] = vec4(1); a[1] = vec4(0); gl_Position = vec4(0); }\n", fs: FS3,
                    tf: [["a[1]"], "INTERLEAVED_ATTRIBS"] },
  tfArrayOutOfBounds: { v: 2, vs: V3 + "out vec4 a[2];\nvoid main(){ a[0] = vec4(1); a[1] = vec4(0); gl_Position = vec4(0); }\n", fs: FS3,
                        tf: [["a[5]"], "INTERLEAVED_ATTRIBS"] },
  tfNotArrayElement: { v: 2, vs: V3 + "out vec4 v;\nvoid main(){ v = vec4(1); gl_Position = vec4(0); }\n", fs: FS3,
                       tf: [["v[0]"], "INTERLEAVED_ATTRIBS"] },
  tfBuiltin: { v: 2, vs: VS3, fs: FS3, tf: [["gl_Position"], "INTERLEAVED_ATTRIBS"] },
  tfInterleavedOver: { v: 2, gen: (gl) => {
      const n = gl.getParameter(gl.MAX_TRANSFORM_FEEDBACK_INTERLEAVED_COMPONENTS) / 4 + 1;
      const [d, u] = vecs(n, (i) => `out vec4 v${i};\n`, (i) => `v${i}=vec4(${i});`);
      return [V3 + d + `void main(){ ${u} gl_Position = vec4(0); }\n`, FS3,
              [Array.from({ length: n }, (_, i) => `v${i}`), "INTERLEAVED_ATTRIBS"]]; } },
  // --- controls (must link) ---
  controlOk: { v: 2, vs: V3 + "in vec4 a;\nout vec4 x;\nvoid main(){ x = a; gl_Position = a; }\n",
               fs: V3 + "precision highp float;\nin vec4 x; out vec4 o;\nvoid main(){ o = x; }\n" },
};

function runCase(name, c, gl) {
  let vs = c.vs, fs = c.fs, tf = c.tf;
  if (c.gen) { [vs, fs, tf] = c.gen(gl); tf = tf || c.tf; }
  const sh = (type, src) => {
    const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
    return { s, ok: gl.getShaderParameter(s, gl.COMPILE_STATUS), log: gl.getShaderInfoLog(s) };
  };
  const v = sh(gl.VERTEX_SHADER, vs), f = sh(gl.FRAGMENT_SHADER, fs);
  const p = gl.createProgram();
  gl.attachShader(p, v.s); gl.attachShader(p, f.s);
  for (const [n, loc] of c.bind || []) gl.bindAttribLocation(p, loc, n);
  if (c.bindMax) gl.bindAttribLocation(p, gl.getParameter(gl.MAX_VERTEX_ATTRIBS) + c.bindMax[1], c.bindMax[0]);
  const bindErr = gl.getError();
  if (tf) gl.transformFeedbackVaryings(p, tf[0], gl[tf[1]]);
  gl.linkProgram(p);
  return { vsOk: v.ok, fsOk: f.ok, vsLog: v.log, fsLog: f.log, bindErr,
           linked: gl.getProgramParameter(p, gl.LINK_STATUS), log: gl.getProgramInfoLog(p), err: gl.getError() };
}
  const gl2 = document.createElement("canvas").getContext("webgl2");
  const gl1 = document.createElement("canvas").getContext("webgl");
  const out = {};
  for (const [name, c] of Object.entries(CASES)) {
    try { out[name] = runCase(name, c, c.v === 1 ? gl1 : gl2); }
    catch (e) { out[name] = { exception: String(e) }; }
  }
  return JSON.stringify(out);
}"""

EXPECTED = {'attribAlias': {'vsOk': True,
                 'fsOk': True,
                 'linked': False,
                 'log': "Attribute 'webgl_7bcad206d9cd79a4' aliases attribute 'webgl_5556b01ba794933c' at "
                        'location 0\n'},
 'attribMatrixAlias': {'vsOk': True,
                       'fsOk': True,
                       'linked': False,
                       'log': "Attribute 'webgl_7bcad206d9cd79a4' aliases attribute 'webgl_d23c3614f42bebfd' "
                              'at location 2\n'},
 'attribMatrixTooBig': {'vsOk': True,
                        'fsOk': True,
                        'linked': False,
                        'log': 'Attribute (webgl_d23c3614f42bebfd) at location 14 is too big to fit\n'},
 'attribLayoutAlias': {'vsOk': True,
                       'fsOk': True,
                       'linked': False,
                       'log': "Attribute 'webgl_7bcad206d9cd79a4' aliases attribute 'webgl_5556b01ba794933c' "
                              'at location 1\n'},
 'attribTooMany': {'vsOk': True,
                   'fsOk': True,
                   'linked': False,
                   'log': 'Too many attributes (webgl_bd2fb766170939c8)\n'},
 'attribTooManyWebgl1': {'vsOk': True,
                         'fsOk': True,
                         'linked': False,
                         'log': 'Too many attributes (webgl_bd2fb766170939c8)\n'},
 'varyingTypeMismatch': {'vsOk': True,
                         'fsOk': True,
                         'linked': False,
                         'log': 'Varying `x`is not linkable between attached shaders.'},
 'varyingInterpMismatch': {'vsOk': True,
                           'fsOk': True,
                           'linked': False,
                           'log': 'Varying `x`is not linkable between attached shaders.'},
 'varyingMissingInVs': {'vsOk': True,
                        'fsOk': True,
                        'linked': False,
                        'log': 'Varying `x` has static-use in the frag shader, but is undeclared in the vert '
                               'shader.'},
 'varyingMissingUnused': {'vsOk': True, 'fsOk': True, 'linked': True, 'log': ''},
 'varyingPrecisionMismatch': {'vsOk': True, 'fsOk': True, 'linked': True, 'log': ''},
 'varyingLayoutMismatch': {'vsOk': False,
                           'fsOk': False,
                           'linked': False,
                           'log': 'Must have a compiled vertex shader attached:\n'
                                  'SHADER_INFO_LOG:\n'
                                  "ERROR: 0:2: 'location' : invalid layout qualifier: only valid on program "
                                  'inputs and outputs\n'},
 'varyingPackingOver': {'vsOk': True,
                        'fsOk': True,
                        'linked': False,
                        'log': 'Statically used varyings do not fit within packing limits. (see GLSL ES '
                               'Specification 1.0.17, p111)'},
 'varyingPackingOverWebgl1': {'vsOk': True,
                              'fsOk': True,
                              'linked': False,
                              'log': 'Statically used varyings do not fit within packing limits. (see GLSL '
                                     'ES Specification 1.0.17, p111)'},
 'varyingStructMismatch': {'vsOk': True,
                           'fsOk': True,
                           'linked': False,
                           'log': 'Varying `s`is not linkable between attached shaders.'},
 'varyingArraySizeMismatch': {'vsOk': True,
                              'fsOk': True,
                              'linked': False,
                              'log': 'Varying `x`is not linkable between attached shaders.'},
 'invariantFragCoord': {'vsOk': True,
                        'fsOk': True,
                        'linked': False,
                        'log': 'gl_Position must be invariant if gl_FragCoord is. (see GLSL ES Specification '
                               '1.0.17, p39)'},
 'invariantMismatch3': {'vsOk': True, 'fsOk': True, 'linked': True, 'log': ''},
 'uniformTypeMismatch': {'vsOk': True,
                         'fsOk': True,
                         'linked': False,
                         'log': 'Uniform `u` is not linkable between attached shaders.'},
 'uniformPrecisionMismatch': {'vsOk': True,
                              'fsOk': True,
                              'linked': False,
                              'log': 'Uniform `u` is not linkable between attached shaders.'},
 'uniformAttribName': {'vsOk': True, 'fsOk': True, 'linked': True, 'log': ''},
 'blockMismatch': {'vsOk': True,
                   'fsOk': True,
                   'linked': False,
                   'log': 'Interface block `B` is not linkable between attached shaders.'},
 'blockLayoutMismatch': {'vsOk': True,
                         'fsOk': False,
                         'linked': False,
                         'log': 'Must have a compiled fragment shader attached:\n'
                                'SHADER_INFO_LOG:\n'
                                "ERROR: 0:3: 'shared' : Only std140 layout is allowed in WebGL\n"},
 'blockFieldUniformName': {'vsOk': True,
                           'fsOk': True,
                           'linked': False,
                           'log': 'Name conflicts between a uniform and a uniform block field: '
                                  'webgl_5556b01ba794933c\n'},
 'blockAmbiguousField': {'vsOk': True,
                         'fsOk': True,
                         'linked': False,
                         'log': "Ambiguous field 'webgl_5556b01ba794933c' in blocks 'webgl_5e6a294ec173711d' "
                                "(VERTEX shader) and 'webgl_e37538215d83cd1f' (FRAGMENT shader) which don't "
                                'have instance names.\n'},
 'uniformVectorsOver': {'vsOk': False,
                        'fsOk': True,
                        'linked': False,
                        'log': 'Must have a compiled vertex shader attached:\n'
                               'SHADER_INFO_LOG:\n'
                               'ERROR: too many uniforms\n'},
 'samplersOver': {'vsOk': True,
                  'fsOk': True,
                  'linked': False,
                  'log': 'FRAGMENT shader texture image units count exceeds MAX_TEXTURE_IMAGE_UNITS(16)\n'},
 'combinedSamplersOver': {'vsOk': True, 'fsOk': True, 'linked': True, 'log': ''},
 'outputLocationAlias': {'vsOk': True,
                         'fsOk': False,
                         'linked': False,
                         'log': 'Must have a compiled fragment shader attached:\n'
                                'SHADER_INFO_LOG:\n'
                                "ERROR: 0:3: 'b' : conflicting output locations with previously defined "
                                "output 'a'\n"},
 'outputMissingLocation': {'vsOk': True,
                           'fsOk': False,
                           'linked': False,
                           'log': 'Must have a compiled fragment shader attached:\n'
                                  'SHADER_INFO_LOG:\n'
                                  "ERROR: 0:3: 'a' : when EXT_blend_func_extended extension is not enabled, "
                                  'must explicitly specify all locations when using multiple fragment '
                                  'outputs\n'
                                  "ERROR: 0:3: 'b' : when EXT_blend_func_extended extension is not enabled, "
                                  'must explicitly specify all locations when using multiple fragment '
                                  'outputs\n'},
 'outputArrayTooBig': {'vsOk': True,
                       'fsOk': False,
                       'linked': False,
                       'log': 'Must have a compiled fragment shader attached:\n'
                              'SHADER_INFO_LOG:\n'
                              "ERROR: 0:3: 'a' : output array locations would exceed MAX_DRAW_BUFFERS\n"},
 'tfMissing': {'vsOk': True,
               'fsOk': True,
               'linked': False,
               'log': 'Transform feedback varying nope does not exist in the vertex shader.\n'},
 'tfDuplicate': {'vsOk': True,
                 'fsOk': True,
                 'linked': False,
                 'log': 'Two transform feedback varyings specify the same output variable '
                        '(webgl_cc4b575f1e53d03d).\n'},
 'tfStruct': {'vsOk': True,
              'fsOk': True,
              'linked': False,
              'log': 'Struct cannot be captured directly (webgl_c56de7baf5e2ca91).\n'},
 'tfStructField': {'vsOk': True,
                   'fsOk': True,
                   'linked': False,
                   'log': 'Transform feedback varying s.a does not exist in the vertex shader.\n'},
 'tfArrayElement': {'vsOk': True,
                    'fsOk': True,
                    'linked': False,
                    'log': 'Capture of array elements is undefined and not supported.\n'},
 'tfArrayOutOfBounds': {'vsOk': True,
                        'fsOk': True,
                        'linked': False,
                        'log': 'Capture of array elements is undefined and not supported.\n'},
 'tfNotArrayElement': {'vsOk': True,
                       'fsOk': True,
                       'linked': False,
                       'log': 'Capture of array elements is undefined and not supported.\n'},
 'tfBuiltin': {'vsOk': True, 'fsOk': True, 'linked': True, 'log': ''},
 'controlOk': {'vsOk': True, 'fsOk': True, 'linked': True, 'log': ''}}


# Varying packing (VaryingPacking, relaxed) and transform feedback before it:
# programs Windows refuses before any driver sees them, and ones it links
# within 64 captured components, so a llvmpipe host judges them as it does.
PACKING_JS = r"""() => {
  const gl = document.createElement("canvas").getContext("webgl2");
  const R = { cases: {} };
// outs: [[type, captured, readByFs]], extra: {ps, fsBuiltin}
function link(name, outs, extra = {}) {
  let vd = "", vb = "", fd = "", fb = "vec4 a = vec4(0);", tf = [];
  outs.forEach(([t, cap, read], k) => {
    const arr = t.match(/\[(\d+)\]$/);
    const base = arr ? t.slice(0, t.indexOf("[")) : t;
    const decl = arr ? `${base} v${k}[${arr[1]}]` : `${base} v${k}`;
    vd += `flat out ${decl};\n`;
    const one = base.startsWith("mat") || base.startsWith("vec") ? `${base}(${k}.0)` : `${k}.0`;
    vb += arr ? [...Array(+arr[1]).keys()].map((i) => `v${k}[${i}] = ${one};`).join(" ") + "\n" : `v${k} = ${one};\n`;
    if (cap) tf.push(`v${k}`);
    if (read) {
      fd += `flat in ${decl};\n`;
      const pick = arr ? `v${k}[0]` : `v${k}`;
      fb += base.startsWith("mat") ? `a += ${pick}[0].xxxx;` : base === "float" ? `a += vec4(${pick});` : `a += ${pick}.xxxx;`;
    }
  });
  const vs = `#version 300 es\n${vd}void main(){\n${vb}gl_Position = vec4(0);${extra.ps ? " gl_PointSize = 1.0;" : ""}\n}\n`;
  if (extra.fsBuiltin === "gl_FragCoord") fb += "a += gl_FragCoord;";
  if (extra.fsBuiltin === "gl_PointCoord") fb += "a += gl_PointCoord.xyxy;";
  if (extra.fsBuiltin === "gl_FrontFacing") fb += "a += gl_FrontFacing ? vec4(1) : vec4(0);";
  const fs = `#version 300 es\nprecision highp float;\n${fd}out vec4 o;\nvoid main(){ ${fb} o = a; }\n`;
  const sh = (ty, src) => { const s = gl.createShader(ty); gl.shaderSource(s, src); gl.compileShader(s); return s; };
  const v = sh(gl.VERTEX_SHADER, vs), f = sh(gl.FRAGMENT_SHADER, fs);
  const p = gl.createProgram();
  gl.attachShader(p, v); gl.attachShader(p, f);
  if (tf.length) gl.transformFeedbackVaryings(p, tf, gl.INTERLEAVED_ATTRIBS);
  gl.linkProgram(p);
  R.cases[name] = { vsOk: gl.getShaderParameter(v, gl.COMPILE_STATUS), fsOk: gl.getShaderParameter(f, gl.COMPILE_STATUS),
                    linked: gl.getProgramParameter(p, gl.LINK_STATUS), log: gl.getProgramInfoLog(p),
                    vsLog: gl.getShaderInfoLog(v), fsLog: gl.getShaderInfoLog(f) };
}
  const n = (count, t, cap = true, read = false) => Array(count).fill([t, cap, read]);
  link("m2_alone_29", [...n(29, "vec4"), ["mat2", true, false]]);
  link("v4x30_fragcoord", n(30, "vec4", true, true), { fsBuiltin: "gl_FragCoord" });
  link("v4x30_pointcoord", n(30, "vec4", true, true), { fsBuiltin: "gl_PointCoord" });
  link("v4x30_frontfacing", n(30, "vec4", true, true), { fsBuiltin: "gl_FrontFacing" });
  link("v4x30_read_ps", n(30, "vec4", false, true), { ps: true });
  link("v4x29_read_ps", n(29, "vec4", false, true), { ps: true });
  link("v4x29_f5_cap", [...n(29, "vec4"), ...n(5, "float")]);
  link("v3x30_f31_cap", [...n(30, "vec3"), ...n(31, "float")]);
  link("v2x61_cap", n(61, "vec2"));
  link("arr_f_cap", [["float[30]", true, false], ...n(29, "vec3")]);
  link("v4x30_cap_ps_unread", n(30, "vec4", false, false), { ps: true });
const TYPES = { float: 1, vec2: 2, vec3: 3, vec4: 4, mat2: 4, mat3: 9, mat4: 16 };
const val = (v, i, k, c) => v * 1000 + i * 100 + k * 10 + c;  // vertex, instance, varying, component

function program(types, mode, pointSize) {
  let decl = "", body = "";
  types.forEach((t, k) => {
    decl += `flat out ${t} v${k};\n`;
    const n = TYPES[t];
    const comps = [...Array(n).keys()].map((c) => `float(gl_VertexID)*1000.0+float(gl_InstanceID)*100.0+${k * 10 + c}.0`);
    body += t.startsWith("mat")
      ? `v${k} = ${t}(${comps.join(",")});\n`
      : `v${k} = ${t === "float" ? "" : t}(${comps.join(",")});\n`;
  });
  const vs = `#version 300 es\n${decl}void main(){\n${body}gl_Position = vec4(0);${pointSize ? ' gl_PointSize = 1.0;' : ''}\n}\n`;
  const fs = "#version 300 es\nprecision highp float;\nout vec4 o;\nvoid main(){ o = vec4(1); }\n";
  const sh = (ty, src) => { const s = gl.createShader(ty); gl.shaderSource(s, src); gl.compileShader(s); return s; };
  const p = gl.createProgram();
  gl.attachShader(p, sh(gl.VERTEX_SHADER, vs)); gl.attachShader(p, sh(gl.FRAGMENT_SHADER, fs));
  gl.transformFeedbackVaryings(p, types.map((_, k) => `v${k}`), mode);
  gl.linkProgram(p);
  return { p, linked: gl.getProgramParameter(p, gl.LINK_STATUS), log: gl.getProgramInfoLog(p) };
}

  const I = gl.INTERLEAVED_ATTRIBS, S = gl.SEPARATE_ATTRIBS;
  const simple = [{ first: 0, count: 8 }];
  const vec4s = (k) => Array(k).fill("vec4");
  const TFCASES = {};
  TFCASES["i120_30vec4"] = [vec4s(30), I, simple];
  TFCASES["i128_32vec4"] = [vec4s(32), I, simple];
  TFCASES["i120_mixed"] = [["mat4", "mat3", "vec3", "float", "mat2", "vec2", ...vec4s(20), "float", "vec4"], I, simple];
  TFCASES["i124_over"] = [vec4s(31), I, simple];
  TFCASES["i132_over"] = [vec4s(33), I, simple];
  TFCASES["s4_mat4"] = [["mat4", "mat4", "mat4", "mat4"], S, simple];
  for (const [name, [types, mode, draws, ps]] of Object.entries(TFCASES)) {
    const r = program(types, mode, ps === undefined ? true : ps);
    R.cases[name] = { linked: r.linked, log: r.log };
  }
  return JSON.stringify(R.cases);
}"""

EXPECTED_PACKING = {'m2_alone_29': {'linked': False, 'log': 'Could not pack varying webgl_f404915fdddbfa54\n'},
 'v4x30_fragcoord': {'linked': False,
                     'log': 'Statically used varyings do not fit within packing limits. (see GLSL ES '
                            'Specification 1.0.17, p111)'},
 'v4x30_pointcoord': {'linked': False,
                      'log': 'Statically used varyings do not fit within packing limits. (see GLSL ES '
                             'Specification 1.0.17, p111)'},
 'v4x30_frontfacing': {'linked': False,
                       'log': 'Statically used varyings do not fit within packing limits. (see GLSL ES '
                              'Specification 1.0.17, p111)'},
 'v4x30_read_ps': {'linked': False, 'log': 'Could not pack varying gl_PointSize\n'},
 'v4x29_read_ps': {'linked': True, 'log': ''},
 'v4x29_f5_cap': {'linked': False,
                  'log': 'Transform feedback varying total components (121) exceed the maximum interleaved '
                         'components (120).\n'},
 'v3x30_f31_cap': {'linked': False,
                   'log': 'Transform feedback varying total components (121) exceed the maximum interleaved '
                          'components (120).\n'},
 'v2x61_cap': {'linked': False,
               'log': 'Transform feedback varying total components (122) exceed the maximum interleaved '
                      'components (120).\n'},
 'arr_f_cap': {'linked': False, 'log': 'Capture of arrays is undefined and not supported.\n'},
 'v4x30_cap_ps_unread': {'linked': True, 'log': ''},
 'i120_30vec4': {'linked': False, 'log': 'Could not pack varying gl_PointSize\n'},
 'i120_mixed': {'linked': False, 'log': 'Could not pack varying webgl_24e06e0a38120b75\n'},
 'i128_32vec4': {'linked': False,
                 'log': 'Transform feedback varying total components (124) exceed the maximum interleaved '
                        'components (120).\n'},
 'i124_over': {'linked': False,
               'log': 'Transform feedback varying total components (124) exceed the maximum interleaved '
                      'components (120).\n'},
 'i132_over': {'linked': False,
               'log': 'Transform feedback varying total components (124) exceed the maximum interleaved '
                      'components (120).\n'},
 's4_mat4': {'linked': False,
             'log': 'Transform feedback varying webgl_971d37580ab6fca8 components (16) exceed the maximum '
                    'separate components (4).\n'}}

def main() -> int:
    from camoufox.sync_api import Camoufox

    failures = []
    kwargs = launch_kwargs(main_world_eval=True, i_know_what_im_doing=True, os="windows", webgl_config=GTX_980)
    with Camoufox(**kwargs) as browser:
        page = browser.new_page()
        page.goto("about:blank")
        got = json.loads(page.evaluate(f"mw:({PAGE_JS})()"))
        packing = json.loads(page.evaluate(f"mw:({PACKING_JS})()"))

    for name, want in EXPECTED_PACKING.items():
        case = packing.get(name, {})
        check(failures, f"{name}: packs as stock Windows",
              {"linked": bool(case.get("linked")), "log": case.get("log")}, want)

    for name, want in EXPECTED.items():
        case = got.get(name, {})
        if "exception" in case:
            check(failures, f"{name}: ran", case["exception"], None)
            continue
        seen = {key: case.get(key) for key in want}
        seen = {key: bool(value) if key != "log" else value for key, value in seen.items()}
        check(failures, f"{name}: as stock Windows", seen, want)

    # A Linux identity: the same limit, refused in Mesa's linker's words.
    kwargs = launch_kwargs(main_world_eval=True, i_know_what_im_doing=True, os="linux", webgl_config=INTEL_HD)
    with Camoufox(**kwargs) as browser:
        page = browser.new_page()
        page.goto("about:blank")
        got = json.loads(page.evaluate(f"mw:({SAMPLERS_JS})()"))
    check(failures, f"Linux: {got['units'] + 1} samplers past the claimed {got['units']} do not link", got["linked"], False)
    check(failures, "Linux: its log is Mesa's", got["log"], "error: Too many fragment shader texture samplers\n")

    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print(f"PASS: {len(EXPECTED) + len(EXPECTED_PACKING)} programs link and log as on stock Windows; a Linux identity's samplers hold")
    return 0


if __name__ == "__main__":
    sys.exit(main())
