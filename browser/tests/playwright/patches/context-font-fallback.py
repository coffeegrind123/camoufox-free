"""
Under a per-context font list, a character none of the listed families has
renders as it would on a host without the others: as the missing-glyph box.

Per-character fallback (gfxFontGroup::WhichPrefFontSupportsChar and
WhichSystemFontSupportsChar) ran outside the context the font list is read
for, and GlobalFontFallback consulted only the launch's allowlist, so a
context that lists one Latin family still drew CJK, Devanagari or Tamil text
from the host's own fonts, which a page measures to see families outside its
list (daijro/camoucat#759, fontlist-fallback-per-context.patch).

The launch is raw (no global fonts allowlist), so only the per-context list
filters. Each candidate character is measured, on a canvas and in the DOM,
against an unassigned codepoint, which no font has and which Firefox draws as
the same four-digit box:

    control  an unlisted context draws at least two candidates from a host
             font (else the check proves nothing, and fails)
    masked   a context listing only Liberation Sans (or Noto Sans) draws every
             one of those as the box
    after    an unlisted context opened after the masked one still draws them
             from the host font: the masked answer was not kept for others

    python browser/tests/playwright/patches/context-font-fallback.py
"""

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import resolve_binary  # noqa: E402

# One character each from scripts the listed family lacks: DejaVu Sans covers
# the first six on any host that has it, the rest need a CJK or Indic font.
CANDIDATES = ["\u0531", "\u10d0", "\u0e81", "\u2801", "\u2d30", "\u07ca",
              "\u4e2d", "\u3042", "\ud55c", "\u0915", "\u0ba4", "\u1200"]
# Unassigned (Greek and Coptic block): no font maps it, so Firefox draws the box.
UNASSIGNED = "\u0378"
# The one family the masked context lists, first one installed: Latin, Greek,
# Cyrillic and (Liberation) Hebrew, none of the candidates' scripts.
LATIN = ["Liberation Sans", "Noto Sans"]

PROBE = """({family, chars, missing}) => {
  const ctx = document.createElement('canvas').getContext('2d');
  ctx.font = `72px "${family}"`;
  const span = document.createElement('span');
  span.style.font = `72px "${family}"`;
  span.style.whiteSpace = 'pre';
  document.body.append(span);
  const dom = c => { span.textContent = c; return span.getBoundingClientRect().width; };
  const out = {};
  for (const c of [...chars, missing])
    out[c] = {canvas: ctx.measureText(c).width, dom: dom(c)};
  span.remove();
  return out;
}"""
INSTALLED = """(f) => {
  const ctx = document.createElement('canvas').getContext('2d');
  const w = font => { ctx.font = font; return ctx.measureText('mmmmmlli1WQ').width; };
  return w(`72px "${f}", monospace`) !== w('72px monospace');
}"""


async def measure(context, family):
    page = await context.new_page()
    await page.goto("about:blank")
    got = await page.evaluate(PROBE, {"family": family, "chars": CANDIDATES, "missing": UNASSIGNED})
    await page.close()
    return got


def boxed(widths, char):
    """Whether `char` is drawn as the box, on the canvas and in the DOM."""
    return all(widths[char][k] == widths[UNASSIGNED][k] for k in ("canvas", "dom"))


async def main() -> int:
    from playwright.async_api import async_playwright

    binary = resolve_binary()
    print(f"Binary: {binary}")
    async with async_playwright() as p:
        browser = await p.firefox.launch(executable_path=str(binary), headless=True)
        try:
            plain = await browser.new_context()
            page = await plain.new_page()
            await page.goto("about:blank")
            family = None
            for candidate in LATIN:
                if await page.evaluate(INSTALLED, candidate):
                    family = candidate
                    break
            await page.close()
            if family is None:
                print(f"FAIL: none of {LATIN} is installed; nothing to list")
                return 1
            control = await measure(plain, family)

            masked_context = await browser.new_context()
            await masked_context.add_init_script(
                f"if (typeof setFontList === 'function') setFontList({json.dumps(family)});")
            masked = await measure(masked_context, family)
            await masked_context.close()

            after = await measure(plain, family)
            await plain.close()
        finally:
            await browser.close()

    usable = [c for c in CANDIDATES if not boxed(control, c)]
    print(f"  listed family: {family}")
    print(f"  drawn from a host font without a list: {' '.join(usable) or 'none'}")
    if len(usable) < 2:
        print("FAIL: fewer than two candidates have a host font here; the check proves nothing")
        return 1

    failures = []
    for c in usable:
        name = f"U+{ord(c):04X}"
        if not boxed(masked, c):
            failures.append(f"{name}: a context listing only {family} drew it from a host font "
                            f"(canvas {masked[c]['canvas']}, box {masked[UNASSIGNED]['canvas']})")
        if after[c] != control[c]:
            failures.append(f"{name}: an unlisted context drew it differently after the masked one "
                            f"({control[c]} before, {after[c]} after)")
    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print(f"PASS: {len(usable)} characters fall back only within the context's list, "
          "and the next context is unaffected")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
