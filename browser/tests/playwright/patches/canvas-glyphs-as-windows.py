r"""
A Windows identity's canvas glyphs are stock Windows Firefox's pixels.

Stock Firefox on Windows draws canvas text with DirectWrite: grayscale
NATURAL (8x1 overscale) or NATURAL_SYMMETRIC (4x4) by SkScalerContext_DW's
size and gasp rules, the font's TrueType instructions run by DirectWrite's
own interpreter, its B/W scan converter with dropout control, then Skia's
mask gamma with contrast 1.0 and gamma 1.8. font-raster-windows.patch
renders the same way (gfx/camoufox/dwglyphs) when fonts:raster is
"windows"; FreeType's coverage differed on most pixels of every glyph.

The expected cells (assets/canvas-glyphs-windows.json) were drawn by stock
Firefox 159.0.1 on Windows 11 22621 from the very font files this build
bundles, loaded as web fonts: 9 fonts plus Arial Bold and Bold Italic,
Times New Roman Bold, Italic and Bold Italic, Calibri Italic and Courier
New Bold (drawn here by weight and style) x 6 sizes x quarter-pixel offsets
x 115 characters, each glyph alone in a canvas, black on transparent. The
asset records each file's MD5, so a changed bundle fails here until the
cells are drawn again from it.

The set includes composites whose component is transformed: Calibri's
inverted ! and ? (scaled by -16382/16384: hinted at the child scale and
interpolated on its scaled originals) and mirrored or turned ones (Я Э э
ģ: same transform, interpolated on font units).

    python browser/tests/playwright/patches/canvas-glyphs-as-windows.py
"""

import asyncio
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import resolve_binary  # noqa: E402

ASSET = Path(__file__).resolve().parent / "assets" / "canvas-glyphs-windows.json"

# Every coverage level DirectWrite's grayscale texture can hold (round(255 *
# n / 16)), through Skia's preblend for black text with DirectWrite's
# contrast and gamma. Any other alpha means FreeType drew the glyph.
DWRITE_BLACK_LEVELS = {0, 18, 35, 53, 70, 87, 104, 121, 138, 153, 169, 185, 200, 215, 230, 243, 255}

# The same cells as the page that drew the asset on Windows: geometry,
# baseline and fill must not change without redrawing it there.
PROBE = """async ([fonts, runs, chars]) => {
  const fnv = (a, basis) => {
    let h = basis >>> 0;
    for (let i = 0; i < a.length; i++) { h ^= a[i]; h = Math.imul(h, 0x01000193) >>> 0; }
    return h.toString(16).padStart(8, "0");
  };
  const out = {};
  for (const [family, file, style] of fonts) for (const [s, dxs] of runs) for (const dx of dxs) {
    const w = Math.ceil(s * 2) + 8, h = Math.ceil(s * 2) + 8;
    const cells = [];
    for (const ch of chars) {
      const c = document.createElement("canvas"); c.width = w; c.height = h;
      const x = c.getContext("2d");
      x.fillStyle = "#000"; x.font = `${style} ${s}px "${family}"`; x.textBaseline = "alphabetic";
      x.fillText(ch, 4 + dx, Math.round(s * 1.5) + 2);
      const d = x.getImageData(0, 0, w, h).data;
      const a = new Uint8Array(w * h);
      for (let i = 0; i < w * h; i++) a[i] = d[i * 4 + 3];
      const levels = [...new Set(a)].sort((p, q) => p - q);
      cells.push([fnv(a, 0x811c9dc5) + fnv(a, 0x050c5d1f), levels]);
    }
    out[`${file}|${s}|${dx}`] = cells;
  }
  return out;
}"""


def bundled_files(binary, wanted):
    """The Windows identity's copy of each file, as measure-text-as-windows finds it."""
    fonts_dir = binary.parent / "fonts"
    found = {}
    for group in ("W", "LW", "MW", "LMW"):
        for path in sorted((fonts_dir / group).glob("*")):
            name = path.name.split("__", 1)[-1].lower()
            if name in wanted and name not in found:
                found[name] = path
    return found


async def probe(binary, fonts, runs, chars):
    from camoufox.async_api import AsyncCamoufox

    async with AsyncCamoufox(headless=True, os="windows", executable_path=str(binary),
                             canvas_noise=False, config={"fonts:raster": "windows"},
                             i_know_what_im_doing=True) as browser:
        page = await browser.new_page()
        await page.set_content("<body></body>")
        await page.evaluate("Promise.all(%s.map(([f, s]) => document.fonts.load(`${s} 16px \"${f}\"`)))"
                            % json.dumps([[family, style] for family, _, style in fonts]))
        return await page.evaluate(PROBE, [fonts, runs, chars])


def main():
    asset = json.loads(ASSET.read_text(encoding="utf-8"))
    binary = resolve_binary()
    files = bundled_files(binary, {f["file"] for f in asset["fonts"]})

    failures = []
    for f in asset["fonts"]:
        path = files.get(f["file"])
        if not path:
            failures.append(f"the build bundles no Windows {f['file']}")
        elif hashlib.md5(path.read_bytes()).hexdigest() != f["md5"]:
            failures.append(f"{f['file']} is not the file the expected cells were drawn from "
                            f"(redraw them on Windows from {path.name})")
    if failures:
        for line in failures:
            print("FAIL", line)
        print("FAIL")
        sys.exit(1)

    fonts = [[f["family"], f["file"], f.get("style", "normal")] for f in asset["fonts"]]
    got = asyncio.run(probe(binary, fonts, asset["runs"], asset["chars"]))

    checked = 0
    for key, want in asset["cells"].items():
        cells = got[key]
        bad = []
        for ch, (digest, levels), expected in zip(asset["chars"], cells, want):
            checked += 1
            if digest == expected:
                continue
            foreign = sorted(set(levels) - DWRITE_BLACK_LEVELS)
            bad.append(f"{ch!r}" + (f" (alpha {foreign[:6]} outside DirectWrite's levels)" if foreign else ""))
        if bad:
            failures.append(f"{key}: {len(bad)}/{len(want)} glyphs differ: {', '.join(bad[:8])}")

    print(f"{checked} glyph cells checked, {len(failures)} runs differ from stock Windows")
    for line in failures[:60]:
        print("FAIL", line)
    print("FAIL" if failures else "PASS")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
