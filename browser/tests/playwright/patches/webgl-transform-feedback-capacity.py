"""
Transform feedback captures as much as the claimed device does, value for value.

Stock llvmpipe takes 64 interleaved components; recorded Windows devices
capture 120 and Linux ones up to 128, so on a host rendering WebGL in software
a program those devices link failed to link. A Linux x86_64 build ships a
llvmpipe that takes 128 (browser/mesa/, scripts/fetch-mesa.py) and the
launcher loads it where the host renders on llvmpipe, as CI's runners do.

Every captured component is a known function of vertex, instance, varying and
component, so a capture that links but writes the wrong place fails here.
The Windows identity (the measured GTX 980) must also link, refuse and pack
exactly as stock Firefox 159 on Windows did (measured 2026-12-02).

    python browser/tests/playwright/patches/webgl-transform-feedback-capacity.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import check, launch_kwargs  # noqa: E402

GTX_980 = ("Google Inc. (NVIDIA)", "ANGLE (NVIDIA, NVIDIA GeForce GTX 980 Direct3D11 vs_5_0 ps_5_0), or similar")
RADEON = ("Mesa", "Radeon HD 3200 Graphics, or similar")

WINDOWS_JS = r"""async () => {
  const gl = document.createElement("canvas").getContext("webgl2");
  const CASES = {};
  const PENDING = [];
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

// draws: [{first, count, instances, indexed, pauseAfter}]
function capture(name, types, mode, draws, pointSize = true) {
  const out = { types: types.join(","), mode: mode === gl.SEPARATE_ATTRIBS ? "separate" : "interleaved" };
  const comps = types.map((t) => TYPES[t]);
  const total = comps.reduce((a, b) => a + b, 0);
  out.components = total;
  const { p, linked, log } = program(types, mode, pointSize);
  out.pointSize = pointSize;
  out.linked = linked; out.log = log;
  if (!linked) { CASES[name] = out; return; }
  gl.useProgram(p);
  const verts = draws.reduce((a, d) => a + d.count * (d.instances || 1), 0);
  const tf = gl.createTransformFeedback();
  gl.bindTransformFeedback(gl.TRANSFORM_FEEDBACK, tf);
  const bufs = [];
  const nbuf = mode === gl.SEPARATE_ATTRIBS ? types.length : 1;
  for (let b = 0; b < nbuf; b++) {
    const buf = gl.createBuffer();
    gl.bindBuffer(gl.TRANSFORM_FEEDBACK_BUFFER, buf);
    const per = mode === gl.SEPARATE_ATTRIBS ? comps[b] : total;
    gl.bufferData(gl.TRANSFORM_FEEDBACK_BUFFER, (verts + 4) * per * 4, gl.STATIC_READ);
    gl.bindBufferBase(gl.TRANSFORM_FEEDBACK_BUFFER, b, buf);
    bufs.push({ buf, per });
  }
  const ibo = gl.createBuffer();
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ibo);
  gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array([5, 3, 1, 4, 2, 0, 7, 6]), gl.STATIC_DRAW);
  const q = gl.createQuery();
  gl.enable(gl.RASTERIZER_DISCARD);
  gl.beginQuery(gl.TRANSFORM_FEEDBACK_PRIMITIVES_WRITTEN, q);
  gl.beginTransformFeedback(gl.POINTS);
  const expectVerts = [];
  for (const d of draws) {
    if (d.indexed) {
      gl.drawElements(gl.POINTS, d.count, gl.UNSIGNED_SHORT, 0);
      [5, 3, 1, 4, 2, 0, 7, 6].slice(0, d.count).forEach((v) => expectVerts.push([v, 0]));
    } else if (d.instances) {
      gl.drawArraysInstanced(gl.POINTS, d.first, d.count, d.instances);
      for (let i = 0; i < d.instances; i++) for (let v = 0; v < d.count; v++) expectVerts.push([d.first + v, i]);
    } else {
      gl.drawArrays(gl.POINTS, d.first, d.count);
      for (let v = 0; v < d.count; v++) expectVerts.push([d.first + v, 0]);
    }
    if (d.pauseAfter) { gl.pauseTransformFeedback(); gl.drawArrays(gl.POINTS, 0, 3); gl.resumeTransformFeedback(); }
  }
  gl.endTransformFeedback();
  gl.endQuery(gl.TRANSFORM_FEEDBACK_PRIMITIVES_WRITTEN);
  gl.disable(gl.RASTERIZER_DISCARD);
  gl.bindTransformFeedback(gl.TRANSFORM_FEEDBACK, null);
  out.error = gl.getError();
  gl.finish();
  PENDING.push([out, q]);
  out.expectedPrimitives = expectVerts.length;
  let bad = 0, checked = 0, firstBad = null;
  bufs.forEach(({ buf, per }, b) => {
    const data = new Float32Array((verts + 4) * per);
    gl.bindBuffer(gl.TRANSFORM_FEEDBACK_BUFFER, buf);
    gl.getBufferSubData(gl.TRANSFORM_FEEDBACK_BUFFER, 0, data);
    expectVerts.forEach(([v, i], n) => {
      let off = n * per;
      const ks = mode === gl.SEPARATE_ATTRIBS ? [b] : types.map((_, k) => k);
      for (const k of ks) {
        for (let c = 0; c < comps[k]; c++) {
          const want = val(v, i, k, c), got = data[off++];
          checked++;
          if (got !== want) { bad++; if (!firstBad) firstBad = { b, n, k, c, want, got }; }
        }
      }
    });
    // Nothing past the last vertex.
    const tail = data.slice(expectVerts.length * per);
    if (tail.some((x) => x !== 0)) { bad++; firstBad = firstBad || { tail: Array.from(tail.slice(0, 8)) }; }
  });
  out.checked = checked; out.bad = bad; out.firstBad = firstBad;
  CASES[name] = out;
}

  const I = gl.INTERLEAVED_ATTRIBS, S = gl.SEPARATE_ATTRIBS;
  const simple = [{ first: 0, count: 8 }];
  const vec4s = (k) => Array(k).fill("vec4");
  capture("i120_noPS", vec4s(30), I, simple, false);
  capture("i120_floats_noPS", Array(120).fill("float"), I, simple, false);
  capture("i120_sessions_noPS", vec4s(30), I, [{ first: 0, count: 3 }, { first: 3, count: 2, pauseAfter: true }, { first: 5, count: 3 }], false);
  capture("i120_instanced_noPS", vec4s(30), I, [{ first: 2, count: 3, instances: 3 }], false);
  capture("i116_PS", vec4s(29), I, simple, true);
  capture("i120_30vec4", vec4s(30), I, simple);
  capture("i120_mixed", ["mat4", "mat3", "vec3", "float", "mat2", "vec2", ...vec4s(20), "float", "vec4"], I, simple);
  capture("i124_over", vec4s(31), I, simple);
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
  CASES[name] = { vsOk: gl.getShaderParameter(v, gl.COMPILE_STATUS), fsOk: gl.getShaderParameter(f, gl.COMPILE_STATUS),
                    linked: gl.getProgramParameter(p, gl.LINK_STATUS), log: gl.getProgramInfoLog(p),
                    vsLog: gl.getShaderInfoLog(v), fsLog: gl.getShaderInfoLog(f) };
}
  const n = (count, t, cap = true, read = false) => Array(count).fill([t, cap, read]);
  link("m2_relaxed_vs_strict", [...n(28, "vec4"), ["mat2", true, false], ["vec2", true, false]]);
  link("m2_alone_29", [...n(29, "vec4"), ["mat2", true, false]]);
  link("v4x29_f4_cap", [...n(29, "vec4"), ...n(4, "float")]);
  link("v4x29_f5_cap", [...n(29, "vec4"), ...n(5, "float")]);
  link("v3x30_f30_cap", [...n(30, "vec3"), ...n(30, "float")]);
  link("v3x30_f31_cap", [...n(30, "vec3"), ...n(31, "float")]);
  link("v2x60_cap", n(60, "vec2"));
  link("v2x61_cap", n(61, "vec2"));
  link("m3x10_cap", n(10, "mat3"));
  link("m3x10_v1_cap", [...n(10, "mat3"), ["float", true, false]]);
  link("m3x10_f10_cap", [...n(10, "mat3"), ...n(10, "float")]);
  link("m3x10_f11_cap", [...n(10, "mat3"), ...n(11, "float")]);
  link("v4x28_unread_uncaptured", [...n(28, "vec4"), ...n(10, "vec4", false, false)]);
  link("v4x31_unread_uncaptured", [...n(20, "vec4"), ...n(20, "vec4", false, false)]);
  const frame = () => new Promise((r) => requestAnimationFrame(() => setTimeout(r, 50)));
  for (let i = 0; i < 20 && PENDING.some(([, q]) => !gl.getQueryParameter(q, gl.QUERY_RESULT_AVAILABLE)); i++) await frame();
  for (const [out, q] of PENDING) out.primitives = gl.getQueryParameter(q, gl.QUERY_RESULT);
  return JSON.stringify({ limits: { interleaved: gl.getParameter(gl.MAX_TRANSFORM_FEEDBACK_INTERLEAVED_COMPONENTS), separate: gl.getParameter(gl.MAX_TRANSFORM_FEEDBACK_SEPARATE_COMPONENTS) }, cases: CASES });
}"""

LINUX_JS = r"""async () => {
  const gl = document.createElement("canvas").getContext("webgl2");
  const CASES = {};
  const PENDING = [];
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

// draws: [{first, count, instances, indexed, pauseAfter}]
function capture(name, types, mode, draws, pointSize = true) {
  const out = { types: types.join(","), mode: mode === gl.SEPARATE_ATTRIBS ? "separate" : "interleaved" };
  const comps = types.map((t) => TYPES[t]);
  const total = comps.reduce((a, b) => a + b, 0);
  out.components = total;
  const { p, linked, log } = program(types, mode, pointSize);
  out.pointSize = pointSize;
  out.linked = linked; out.log = log;
  if (!linked) { CASES[name] = out; return; }
  gl.useProgram(p);
  const verts = draws.reduce((a, d) => a + d.count * (d.instances || 1), 0);
  const tf = gl.createTransformFeedback();
  gl.bindTransformFeedback(gl.TRANSFORM_FEEDBACK, tf);
  const bufs = [];
  const nbuf = mode === gl.SEPARATE_ATTRIBS ? types.length : 1;
  for (let b = 0; b < nbuf; b++) {
    const buf = gl.createBuffer();
    gl.bindBuffer(gl.TRANSFORM_FEEDBACK_BUFFER, buf);
    const per = mode === gl.SEPARATE_ATTRIBS ? comps[b] : total;
    gl.bufferData(gl.TRANSFORM_FEEDBACK_BUFFER, (verts + 4) * per * 4, gl.STATIC_READ);
    gl.bindBufferBase(gl.TRANSFORM_FEEDBACK_BUFFER, b, buf);
    bufs.push({ buf, per });
  }
  const ibo = gl.createBuffer();
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ibo);
  gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array([5, 3, 1, 4, 2, 0, 7, 6]), gl.STATIC_DRAW);
  const q = gl.createQuery();
  gl.enable(gl.RASTERIZER_DISCARD);
  gl.beginQuery(gl.TRANSFORM_FEEDBACK_PRIMITIVES_WRITTEN, q);
  gl.beginTransformFeedback(gl.POINTS);
  const expectVerts = [];
  for (const d of draws) {
    if (d.indexed) {
      gl.drawElements(gl.POINTS, d.count, gl.UNSIGNED_SHORT, 0);
      [5, 3, 1, 4, 2, 0, 7, 6].slice(0, d.count).forEach((v) => expectVerts.push([v, 0]));
    } else if (d.instances) {
      gl.drawArraysInstanced(gl.POINTS, d.first, d.count, d.instances);
      for (let i = 0; i < d.instances; i++) for (let v = 0; v < d.count; v++) expectVerts.push([d.first + v, i]);
    } else {
      gl.drawArrays(gl.POINTS, d.first, d.count);
      for (let v = 0; v < d.count; v++) expectVerts.push([d.first + v, 0]);
    }
    if (d.pauseAfter) { gl.pauseTransformFeedback(); gl.drawArrays(gl.POINTS, 0, 3); gl.resumeTransformFeedback(); }
  }
  gl.endTransformFeedback();
  gl.endQuery(gl.TRANSFORM_FEEDBACK_PRIMITIVES_WRITTEN);
  gl.disable(gl.RASTERIZER_DISCARD);
  gl.bindTransformFeedback(gl.TRANSFORM_FEEDBACK, null);
  out.error = gl.getError();
  gl.finish();
  PENDING.push([out, q]);
  out.expectedPrimitives = expectVerts.length;
  let bad = 0, checked = 0, firstBad = null;
  bufs.forEach(({ buf, per }, b) => {
    const data = new Float32Array((verts + 4) * per);
    gl.bindBuffer(gl.TRANSFORM_FEEDBACK_BUFFER, buf);
    gl.getBufferSubData(gl.TRANSFORM_FEEDBACK_BUFFER, 0, data);
    expectVerts.forEach(([v, i], n) => {
      let off = n * per;
      const ks = mode === gl.SEPARATE_ATTRIBS ? [b] : types.map((_, k) => k);
      for (const k of ks) {
        for (let c = 0; c < comps[k]; c++) {
          const want = val(v, i, k, c), got = data[off++];
          checked++;
          if (got !== want) { bad++; if (!firstBad) firstBad = { b, n, k, c, want, got }; }
        }
      }
    });
    // Nothing past the last vertex.
    const tail = data.slice(expectVerts.length * per);
    if (tail.some((x) => x !== 0)) { bad++; firstBad = firstBad || { tail: Array.from(tail.slice(0, 8)) }; }
  });
  out.checked = checked; out.bad = bad; out.firstBad = firstBad;
  CASES[name] = out;
}

  const I = gl.INTERLEAVED_ATTRIBS, S = gl.SEPARATE_ATTRIBS;
  const simple = [{ first: 0, count: 8 }];
  const vec4s = (k) => Array(k).fill("vec4");
  capture("i128_32vec4_noPS", vec4s(32), I, simple, false);
  capture("i128_floats_noPS", Array(128).fill("float"), I, simple, false);
  capture("i128_sessions_noPS", vec4s(32), I, [{ first: 0, count: 3 }, { first: 3, count: 2, pauseAfter: true }, { first: 5, count: 3 }], false);
  capture("s4_mat4", ["mat4", "mat4", "mat4", "mat4"], S, simple);
  const frame = () => new Promise((r) => requestAnimationFrame(() => setTimeout(r, 50)));
  for (let i = 0; i < 20 && PENDING.some(([, q]) => !gl.getQueryParameter(q, gl.QUERY_RESULT_AVAILABLE)); i++) await frame();
  for (const [out, q] of PENDING) out.primitives = gl.getQueryParameter(q, gl.QUERY_RESULT);
  return JSON.stringify({ limits: { interleaved: gl.getParameter(gl.MAX_TRANSFORM_FEEDBACK_INTERLEAVED_COMPONENTS), separate: gl.getParameter(gl.MAX_TRANSFORM_FEEDBACK_SEPARATE_COMPONENTS) }, cases: CASES });
}"""

# Stock Windows: link status, log, wrong values and primitives written.
EXPECTED_WINDOWS = {'i120_noPS': {'linked': True, 'log': '', 'bad': 0, 'primitives': 8},
 'i120_floats_noPS': {'linked': True, 'log': '', 'bad': 0, 'primitives': 8},
 'i120_sessions_noPS': {'linked': True, 'log': '', 'bad': 0, 'primitives': 8},
 'i120_instanced_noPS': {'linked': True, 'log': '', 'bad': 0, 'primitives': 9},
 'i116_PS': {'linked': True, 'log': '', 'bad': 0, 'primitives': 8},
 'i120_30vec4': {'linked': False,
                 'log': 'Could not pack varying gl_PointSize\n',
                 'bad': None,
                 'primitives': None},
 'i120_mixed': {'linked': False,
                'log': 'Could not pack varying webgl_24e06e0a38120b75\n',
                'bad': None,
                'primitives': None},
 'i124_over': {'linked': False,
               'log': 'Transform feedback varying total components (124) exceed the maximum interleaved '
                      'components (120).\n',
               'bad': None,
               'primitives': None}}

# Stock Windows: programs that pack or refuse above 64 captured components.
EXPECTED_PACKING = {'m2_relaxed_vs_strict': {'linked': True, 'log': ''},
 'm2_alone_29': {'linked': False, 'log': 'Could not pack varying webgl_f404915fdddbfa54\n'},
 'v4x29_f4_cap': {'linked': True, 'log': ''},
 'v4x29_f5_cap': {'linked': False,
                  'log': 'Transform feedback varying total components (121) exceed the maximum interleaved '
                         'components (120).\n'},
 'v3x30_f30_cap': {'linked': True, 'log': ''},
 'v3x30_f31_cap': {'linked': False,
                   'log': 'Transform feedback varying total components (121) exceed the maximum interleaved '
                          'components (120).\n'},
 'v2x60_cap': {'linked': True, 'log': ''},
 'v2x61_cap': {'linked': False,
               'log': 'Transform feedback varying total components (122) exceed the maximum interleaved '
                      'components (120).\n'},
 'm3x10_cap': {'linked': True, 'log': ''},
 'm3x10_v1_cap': {'linked': True, 'log': ''},
 'm3x10_f10_cap': {'linked': True, 'log': ''},
 'm3x10_f11_cap': {'linked': True, 'log': ''},
 'v4x28_unread_uncaptured': {'linked': True, 'log': ''},
 'v4x31_unread_uncaptured': {'linked': True, 'log': ''}}


def evaluate(js: str, **identity) -> dict:
    from camoufox.sync_api import Camoufox

    kwargs = launch_kwargs(main_world_eval=True, i_know_what_im_doing=True, **identity)
    with Camoufox(**kwargs) as browser:
        page = browser.new_page()
        page.goto("about:blank")
        return json.loads(page.evaluate(f"mw:({js})()"))


def main() -> int:
    failures = []

    print("  Windows identity (GTX 980):")
    got = evaluate(WINDOWS_JS, os="windows", webgl_config=GTX_980)
    check(failures, "interleaved components claimed", got["limits"]["interleaved"], 120)
    for name, want in EXPECTED_WINDOWS.items():
        case = got["cases"].get(name, {})
        seen = {"linked": bool(case.get("linked")), "log": case.get("log"),
                "bad": case.get("bad"), "primitives": case.get("primitives")}
        check(failures, f"{name}: captures as stock Windows", seen, want)
    for name, want in EXPECTED_PACKING.items():
        case = got["cases"].get(name, {})
        check(failures, f"{name}: links as stock Windows",
              {"linked": bool(case.get("linked")), "log": case.get("log")}, want)

    print("  Linux identity claiming 128 components (Radeon HD 3200, radeonsi):")
    got = evaluate(LINUX_JS, os="linux", webgl_config=RADEON)
    check(failures, "interleaved components claimed", got["limits"]["interleaved"], 128)
    for name, case in got["cases"].items():
        check(failures, f"{name}: links", case.get("linked"), True)
        check(failures, f"{name}: every captured component is right", case.get("bad"), 0)
        check(failures, f"{name}: primitives written", case.get("primitives"), case.get("expectedPrimitives"))

    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print("PASS: transform feedback captures what the claimed device captures, value for value")
    return 0


if __name__ == "__main__":
    sys.exit(main())
