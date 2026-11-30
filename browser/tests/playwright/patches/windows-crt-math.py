r"""
Math.sin/cos/tan/pow give Windows' results, to the last bit.

The last bit of these differs between math libraries, so one call tells a page
which one it is talking to -- and a Linux build claiming Windows answered with
glibc's (or fdlibm's). windows-crt-math.patch computes them as the Windows CRT
does (browser/additions/js/src/builtin/UcrtMath*.c); the launcher turns it on
for a Windows identity on another host (javascript.options.use_ucrt_math).

The reference, assets/windows-crt-math.json, is what stock Firefox on Windows
returned for the same inputs (browser/tests/ucrt-math/record_firefox.py), so
this checks the whole path a page sees: the interpreter, the JITs (the probe
runs hot), constant folding, and SpiderMonkey's own exponent fast paths around
pow. browser/tests/ucrt-math/check.py covers the C alone, against ucrtbase.dll,
on a much larger set.

It also reads the sign of the NaN `Infinity % 2` makes, cold and hot: Windows
Firefox reads the positive one, which its fmod (the CRT's) returns, where an
invalid x86 SSE operation gives the negative one (#453).

A control run with the pref off must differ, or the reference would not be
telling the two apart.

    python browser/tests/playwright/patches/windows-crt-math.py
"""

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import resolve_binary  # noqa: E402

HERE = Path(__file__).resolve().parent
REFERENCE = json.loads((HERE / "assets" / "windows-crt-math.json").read_text())
PROBE = (HERE.parents[1] / "ucrt-math" / "probe.js").read_text()
TIMEOUT_MS = 120_000
# The high 32 bits of Infinity % 2 with run-time operands, interpreted and after 30,000 calls. Stock Firefox
# 159.0 read 7ff80000 both ways on a hosted Windows x64 runner (e2e run 41640652457), as did 158.0.1 in three
# launches (e2e run 41649632064), and 159.0.1 on Windows 11 cold, hot and as a literal (2026-11-30).
MOD_NAN = """([a, b]) => {
  const f = new Float64Array(1), u = new Uint32Array(f.buffer);
  const hi = (x) => { f[0] = x; return u[1].toString(16); };
  const mod = (x, y) => x % y;
  const cold = hi(mod(a, b));
  let r;
  for (let i = 0; i < 30000; i++) r = mod(a, b);
  return [cold, hi(r)];
}"""
WINDOWS_MOD_NAN = ["7ff80000", "7ff80000"]


async def run_probe(binary, prefs):
    from camoufox.async_api import AsyncCamoufox

    async with AsyncCamoufox(headless=True, executable_path=str(binary), os="windows",
                             firefox_user_prefs=prefs, i_know_what_im_doing=True) as browser:
        page = await browser.new_page()
        page.set_default_timeout(TIMEOUT_MS)
        got = await page.evaluate(PROBE, REFERENCE["input"])
        # In the page's own script, as stock was read.
        await page.set_content(f"<script>document.title = JSON.stringify(({MOD_NAN})([Infinity, 2]));</script>")
        got["mod_nan"] = json.loads(await page.title())
        return got


def mismatches(got):
    """{name: (differing, total)} against the Windows reference."""
    want = REFERENCE["expected"]
    out = {}
    for phase in ("cold", "hot"):
        for name, values in want["results"].items():
            out[f"{phase} {name}"] = differing(got[phase][name], values)
    out["constant-folded"] = differing(got["constants"], want["constants"])
    out[f"NaN sign of Infinity % 2, cold and hot (read {got['mod_nan']})"] = differing(got["mod_nan"], WINDOWS_MOD_NAN)
    return out


def differing(got, want):
    """(differing, total); a missing result counts as differing, so a probe
    that returns too little cannot pass."""
    bad = sum(1 for a, b in zip(got, want) if a != b) + abs(len(want) - len(got))
    return bad, len(want)


def main() -> int:
    binary = resolve_binary()
    windows = mismatches(asyncio.run(run_probe(binary, {})))
    control = mismatches(asyncio.run(run_probe(binary, {"javascript.options.use_ucrt_math": False})))

    print(f"reference: {REFERENCE['firefox']} on Windows")
    failures = []
    for key, (bad, total) in windows.items():
        print(f"  {key}: {total - bad}/{total} match")
        if bad:
            failures.append(f"{key}: {bad} of {total} results differ from Windows")

    control_bad = sum(control[f"cold {name}"][0] for name in ("sin", "cos", "tan"))
    print(f"  control (use_ucrt_math off): {control_bad} sin/cos/tan results differ, as they must")
    if not control_bad:
        failures.append(
            "with javascript.options.use_ucrt_math off the results still match Windows: "
            "the reference no longer tells the host libm from the CRT"
        )

    for failure in failures:
        print("FAIL:", failure)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
