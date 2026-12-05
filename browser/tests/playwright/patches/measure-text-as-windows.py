r"""
A Windows identity's measureText() gives stock Windows Firefox's numbers.

Stock Firefox on Windows (ClearType on, natural measuring: the defaults)
measures each glyph with DirectWrite's design metrics: the advance and the
outline box in font units, times float(size / unitsPerEm), never snapped to
pixels (gfxDWriteFont::MeasureGlyphWidth, GetGlyphBounds). FreeType snapped
the box to whole pixels (actualBoundingBoxLeft 0, descent 3 where Windows
says -0.729 and 3.08 for 11pt Arial) and sized the face in 26.6, so the
canvas's quantized 14.6333px loaded as 14.6406px and widths drifted.

The expected values are computed here from the very font files the build
reads for Windows, with Windows' arithmetic: canvas quantizes the size to 7
significant bits (QuantizeFontSize) and CSS rounds it to 1/60 px; the advance
is a float product rounded to 16.16, then to app units. Measured 2026-12-05:
this model reproduced 17098 of 17100 single-character measureText results
of stock Firefox 159.0.1 on Windows 11 22621 (10 fonts x 18 sizes x 95
characters; the two misses are Times New Roman 14.6667px ',' and '.', one
app unit apart on a half), so it is a stand-in for stock Windows that does
not depend on the reference machine's font versions.

    python browser/tests/playwright/patches/measure-text-as-windows.py
"""

import asyncio
import math
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import resolve_binary  # noqa: E402

# Family -> the Windows file name the bundle stores it under.
FONTS = {
    "Arial": "arial.ttf",
    "Times New Roman": "times.ttf",
    "Verdana": "verdana.ttf",
    "Segoe UI": "segoeui.ttf",
    "Courier New": "cour.ttf",
    "Georgia": "georgia.ttf",
    "Tahoma": "tahoma.ttf",
}
SIZES = [9, 12, 14.6667, 16, 21.3333, 48]
CHARS = [chr(c) for c in range(33, 127)]
# The two cases the model misses on stock Windows itself (see above).
KNOWN_MISSES = {("Times New Roman", 14.6667, ","), ("Times New Roman", 14.6667, ".")}
APP_UNITS = 60
# Windows' value differs by a float rounding at most; anything looser is a miss.
TOLERANCE = 2e-3

PROBE = """([fonts, sizes, chars]) => {
  const c = document.createElement('canvas').getContext('2d');
  const out = {};
  for (const f of fonts) for (const s of sizes) {
    c.font = `${s}px "${f}"`;
    out[`${f}|${s}`] = chars.map((ch) => {
      const m = c.measureText(ch);
      return [m.width, m.actualBoundingBoxLeft, m.actualBoundingBoxRight,
              m.actualBoundingBoxAscent, m.actualBoundingBoxDescent];
    });
  }
  return out;
}"""


def f32(x):
    return struct.unpack("<f", struct.pack("<f", x))[0]


class Sfnt:
    """The few TrueType tables DirectWrite's design metrics come from."""

    def __init__(self, data):
        self.data = data
        count = struct.unpack_from(">H", data, 4)[0]
        self.tables = {}
        for i in range(count):
            tag, _, offset, length = struct.unpack_from(">4sIII", data, 12 + 16 * i)
            self.tables[tag.decode("latin-1")] = (offset, length)
        head = self.tables["head"][0]
        self.units_per_em = struct.unpack_from(">H", data, head + 18)[0]
        self.long_loca = struct.unpack_from(">h", data, head + 50)[0] == 1
        self.num_hmetrics = struct.unpack_from(">H", data, self.tables["hhea"][0] + 34)[0]
        self.cmap = self._cmap()

    def _cmap(self):
        base = self.tables["cmap"][0]
        count = struct.unpack_from(">H", self.data, base + 2)[0]
        for i in range(count):
            platform, encoding, offset = struct.unpack_from(">HHI", self.data, base + 4 + 8 * i)
            sub = base + offset
            if (platform, encoding) in ((3, 1), (0, 3)) and struct.unpack_from(">H", self.data, sub)[0] == 4:
                return self._format4(sub)
        raise ValueError("no BMP format 4 cmap")

    def _format4(self, sub):
        seg2 = struct.unpack_from(">H", self.data, sub + 6)[0]
        segs = seg2 // 2
        ends = struct.unpack_from(f">{segs}H", self.data, sub + 14)
        starts = struct.unpack_from(f">{segs}H", self.data, sub + 16 + seg2)
        deltas = struct.unpack_from(f">{segs}h", self.data, sub + 16 + 2 * seg2)
        range_at = sub + 16 + 3 * seg2
        ranges = struct.unpack_from(f">{segs}H", self.data, range_at)
        out = {}
        for s in range(segs):
            for code in range(starts[s], ends[s] + 1):
                if code > 0xFFFE or not 32 <= code < 127:
                    continue
                if ranges[s] == 0:
                    gid = (code + deltas[s]) & 0xFFFF
                else:
                    at = range_at + 2 * s + ranges[s] + 2 * (code - starts[s])
                    gid = struct.unpack_from(">H", self.data, at)[0]
                    gid = (gid + deltas[s]) & 0xFFFF if gid else 0
                out[code] = gid
        return out

    def advance_lsb(self, gid):
        hmtx = self.tables["hmtx"][0]
        if gid < self.num_hmetrics:
            return struct.unpack_from(">Hh", self.data, hmtx + 4 * gid)
        advance = struct.unpack_from(">H", self.data, hmtx + 4 * (self.num_hmetrics - 1))[0]
        lsb = struct.unpack_from(">h", self.data, hmtx + 4 * self.num_hmetrics + 2 * (gid - self.num_hmetrics))[0]
        return advance, lsb

    def box(self, gid):
        """(xMin, yMin, xMax, yMax) from the glyf header, or None if empty."""
        loca = self.tables["loca"][0]
        if self.long_loca:
            start, end = struct.unpack_from(">II", self.data, loca + 4 * gid)
        else:
            start, end = (2 * v for v in struct.unpack_from(">HH", self.data, loca + 2 * gid))
        if start == end:
            return None
        _, x_min, y_min, x_max, y_max = struct.unpack_from(">hhhhh", self.data, self.tables["glyf"][0] + start)
        return x_min, y_min, x_max, y_max


def canvas_size(px):
    """QuantizeFontSize (7 significant bits, float32), then app units."""
    a = f32(px)
    d = f32(a * f32((1 << 17) + 1))
    t = f32(d - a)
    return math.floor(f32(d - t) * APP_UNITS + 0.5) / APP_UNITS


def expected(font, px, ch):
    gid = font.cmap[ord(ch)]
    advance, lsb = font.advance_lsb(gid)
    scale = f32(canvas_size(px) / font.units_per_em)
    fixed = f32(advance * scale) * 65536.0
    fixed = math.floor(fixed + 0.5) if fixed >= 0 else -math.floor(-fixed + 0.5)
    width = math.floor(fixed * APP_UNITS / 65536 + 0.5) / APP_UNITS
    box = font.box(gid)
    if box is None:
        return [width, None]
    x_min, y_min, x_max, y_max = box
    return [width, -lsb * scale, (lsb + x_max - x_min) * scale, y_max * scale, -y_min * scale]


def windows_font_files(binary):
    fonts_dir = binary.parent / "fonts"
    found = {}
    for group in ("W", "LW", "MW", "LMW"):
        for path in (fonts_dir / group).glob("*"):
            name = path.name.split("__", 1)[-1].lower()
            for family, file_name in FONTS.items():
                if name == file_name and family not in found:
                    found[family] = path
    return found


async def measure(binary):
    from camoufox.async_api import AsyncCamoufox

    async with AsyncCamoufox(headless=True, os="windows", executable_path=str(binary),
                             i_know_what_im_doing=True) as browser:
        page = await browser.new_page()
        await page.set_content("<body></body>")
        return await page.evaluate(PROBE, [list(FONTS), SIZES, CHARS])


def main():
    binary = resolve_binary()
    files = windows_font_files(binary)
    missing = sorted(set(FONTS) - set(files))
    if missing:
        print(f"FAIL the build bundles no Windows file for {missing}")
        sys.exit(1)
    fonts = {family: Sfnt(path.read_bytes()) for family, path in files.items()}
    got = asyncio.run(measure(binary))

    failures, checked = [], 0
    for family, font in fonts.items():
        for px in SIZES:
            row = got[f"{family}|{px}"]
            for ch, values in zip(CHARS, row):
                if (family, px, ch) in KNOWN_MISSES:
                    continue
                want = expected(font, px, ch)
                checked += 1
                if want[1] is None:
                    want = want[:1]
                    values = values[:1]
                if any(abs(a - b) > TOLERANCE for a, b in zip(values, want)):
                    failures.append(f"{family} {px}px {ch!r}: got {[round(v, 4) for v in values]}, "
                                    f"Windows {[round(v, 4) for v in want]}")

    print(f"{checked} glyphs checked, {len(failures)} differ from stock Windows")
    for line in failures[:40]:
        print("FAIL", line)
    print("FAIL" if failures else "PASS")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
