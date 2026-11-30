"""
Verify speechSynthesis.speak() on a spoofed voice behaves like a real voice.

A spoofed voice has no speech engine behind it. voice-spoofing.patch used to fire
an `error` event for it unless `voices:fakeCompletion` was set, and even then it
fired `start` and `end` in the same instant. A real voice never errors on a plain
utterance, and its `end` arrives after the text has been spoken. Both were tells.

The host's own speech backend must not matter either. On a Linux host where
speech-dispatcher cannot start, Firefox broadcasts a voices error, and every
page used to error its queued utterances. A spoofed Windows identity's voices
do not depend on the host's daemon, so the guard runs with it unreachable.

What PASS means:
    * the page sees spoofed voices at all (so the check is not vacuous);
    * speaking 25 characters on one fires `start`, then `end`, and no `error`;
    * `end` arrives at least 1.5 s after `start` (the text takes 2 s at ~150
      words per minute), not in the same tick; no upper bound, which measured
      the runner;
    * its `elapsedTime` is the time since `start`, as a real voice's is (SAPI
      reports the time that passed): it matches the span the page saw, and it
      is not exactly the 2 s the length formula gives, which a late `end` used
      to carry anyway.

    python browser/tests/playwright/patches/spoofed-voice-speaks.py
"""

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import resolve_binary  # noqa: E402

TEXT = "a" * 25  # 25 chars at 12.5 chars/s = 2.0s
NOMINAL_S = 2.0
# elapsedTime is measured in the parent; the page's span adds two IPC hops and
# its own event-loop lag.
SPAN_SLACK_MS = 300
PROBE = """async (text) => {
  let voices = speechSynthesis.getVoices();
  if (!voices.length) {
    await new Promise(r => { speechSynthesis.onvoiceschanged = r; setTimeout(r, 3000); });
    voices = speechSynthesis.getVoices();
  }
  if (!voices.length) return {voices: 0};
  const u = new SpeechSynthesisUtterance(text);
  u.voice = voices[0];
  const events = [];
  const t0 = performance.now();
  const done = new Promise(resolve => {
    for (const type of ['start', 'end', 'error']) {
      u.addEventListener(type, (e) => {
        events.push([type, Math.round(performance.now() - t0), e.elapsedTime]);
        if (type !== 'start') resolve();
      });
    }
    setTimeout(resolve, 10000);
  });
  speechSynthesis.speak(u);
  await done;
  return {voices: voices.length, events};
}"""


async def main() -> int:
    from camoufox.async_api import AsyncCamoufox

    # An unreachable speech-dispatcher socket: the host backend fails to start,
    # as it does on a machine without the daemon.
    env = {**os.environ, "SPEECHD_ADDRESS": "unix_socket:/nonexistent/speechd.sock"}
    async with AsyncCamoufox(headless=True, os="windows", env=env,
                             executable_path=str(resolve_binary())) as browser:
        page = await browser.new_page()
        await page.goto("about:blank")
        got = await page.evaluate(PROBE, TEXT)
    print(f"  {got}")

    if not got["voices"]:
        print("  FAIL: the page sees no voices, so nothing was tested")
        return 1
    kinds = [event[0] for event in got["events"]]
    if kinds != ["start", "end"]:
        print(f"  FAIL: expected start then end, got {kinds}")
        return 1
    spoken = got["events"][1][1] - got["events"][0][1]
    if spoken < 1500:
        print(f"  FAIL: end came {spoken}ms after start, expected at least 1500ms")
        return 1
    elapsed_ms = got["events"][1][2] * 1000
    if got["events"][1][2] == NOMINAL_S:
        print(f"  FAIL: end's elapsedTime is exactly the {NOMINAL_S}s formula, not the time that passed")
        return 1
    if abs(elapsed_ms - spoken) > SPAN_SLACK_MS:
        print(f"  FAIL: end's elapsedTime {elapsed_ms:.0f}ms, the page saw {spoken}ms between start and end")
        return 1
    print(f"  PASS: start, then end {spoken}ms later with elapsedTime {elapsed_ms:.0f}ms, no error")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
