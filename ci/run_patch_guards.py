#!/usr/bin/env python3
"""Patch-guard gates: browser/tests/playwright/patches/*.py, one standalone guard per shipped behaviour.

Whether the patches *apply* is the build's job (browser/scripts/patch.py fails it).
These check that what they do still works in the built browser -- the most
direct evidence that a Firefox bump did not quietly neuter a patch that still
applies cleanly, which is the failure mode a compile check cannot catch.

The guards fall into three groups, each its own suite and CI job:

  spoofing    a spoofed value still reaches the page and holds together
  automation  Playwright stays invisible to the page and never deadlocks it
  parity      what a page, or the OS, can observe matches stock Firefox

Each guard is a standalone script exiting 0 or 1. Policy allows zero failures.
Every guard belongs to exactly one group (ci/tests checks this), so a new one
cannot be left out of CI.

Run:
    python3 -m ci.run_patch_guards --binary /path/to/camoucat-bin
    python3 -m ci.run_patch_guards --binary /path/to/camoucat-bin --group automation
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import results as evidence
from ._util import EVIDENCE_DIR, REPO_ROOT, log, run

GUARD_DIR = REPO_ROOT / "browser" / "tests" / "playwright" / "patches"


GROUPS: Dict[str, Tuple[str, ...]] = {
    "spoofing": (
        "animation-timing",
        "audio-matches-stock",
        "baseline-protections",
        "bundled-font-groups",
        "context-app-version",
        "context-font-fallback",
        "context-font-local-routes",
        "context-http-user-agent",
        "context-lists-across-processes",
        "context-locale-follows",
        "context-os-system-font",
        "context-voice-names",
        "context-voice-pool",
        "context-webgl-tables",
        "cpu-vendor-estimates",
        "detached-window-stock-values",
        "display-scale-resolution",
        "do-not-track",
        "emoji-fallback-font-faces",
        "fingerprint-setter-seal",
        "font-fallback-windows",
        "geolocation-accuracy",
        "headless-claimed-screen",
        "ipv4-only-network",
        "locale-explicit-names",
        "media-devices-coherence",
        "native-line-break",
        "navigation-preconnect-proxied",
        "offscreen-webgl2-follows-canvas",
        "spoofed-voice-speaks",
        "startup-prefs",
        "startup-size-frame-extents",
        "system-font-alias-stall",
        "system-ui-font-spoofing",
        "timezone-local-time",
        "timezone-stable",
        "touchscreen-digitizer",
        "webgl-claimed-limits-enforced",
        "webgl-emulated-limits",
        "webgl-links-as-angle",
        "webgl-live-state",
        "webgl-renderer-pair",
        "webgl-spoofed-limit-cost",
        "webgl-transform-feedback-capacity",
        "webgl-viewport-point-limits",
        "webauthn-client-capabilities",
        "webrtc-context-ip",
        "webrtc-port-range",
        "webrtc-proxy-local-network",
        "webrtc-proxy-no-udp-around",
        "webrtc-socks5-udp",
        "window-fits-screen",
        "window-screen-origin",
        "window-sizing-claimed-os",
        "worker-config-reads",
    ),
    "automation": (
        "about-pages-load",
        "addons-install-once",
        "closed-page-released",
        "context-process-isolation",
        "debug-logging-off",
        "driver-stack-frames",
        "fonts-ready-driver",
        "force-scope-access",
        "humanize",
        "humanize-edge-deadlock",
        "humanize-mouse-trajectory",
        "humanize-pacing",
        "input-ack-backstop",
        "isolated-evaluate",
        "main-world-eval",
        "main-world-eval-globals",
        "main-world-init-script",
        "mouse-boundary-sweep",
        "near-edge-mouse-deadlock",
        "new-page-context-close",
        "noop-mousemove-deadlock",
        "occluded-window-active",
        "pointer-lock-offscreen",
        "proxy-auth-isolation",
        "screencast-follows-scroll",
        "screenshot-canvas-release",
        "socks5-auth",
        "socks5-proxy-auth",
        "tab-switch-budget",
        "trusted-events",
        "ubo-lists-frozen",
        "ubo-speculative-loading",
        "ubo-seeded-start",
        "visible-automation-cues",
        "webdriver-bidi-tabs",
        "worker-promise-attach",
    ),
    "parity": (
        "bare-launch-host-fonts",
        "canvas-glyphs-as-windows",
        "browser-ui-branding",
        "certificate-revocations",
        "contentaccessible-parity",
        "context-proxy-browser-traffic",
        "cpu-arm-raster-wide",
        "cpu-emulation-timing",
        "css-device-size-fractional",
        "driven-bfcache",
        "driven-click-count",
        "driven-click-hold",
        "driven-click-throughput",
        "driven-cross-site-frames",
        "driven-dblclick-gap",
        "driven-drag-gtk",
        "driven-drag-windows",
        "driven-empty-error",
        "driven-evaluate-globals",
        "driven-exit-point",
        "driven-fill-paste",
        "driven-global-order",
        "driven-input-driver-mode",
        "driven-input-timestamp-grid",
        "driven-key-repeat",
        "driven-move-coalescing",
        "driven-move-device-pixels",
        "driven-page-real-focus",
        "driven-right-click-order",
        "driven-wheel-notches",
        "enterprise-policies",
        "firefox-version-pin",
        "geolocation-permission",
        "getter-cost-parity",
        "gfx-probes-packaged",
        "gnome-window-frame-headless",
        "headless-gpu-webrender",
        "headless-software-webgl",
        "http2-frames-parity",
        "home-directory-hidden",
        "juggler-initial-blank-context",
        "juggler-input-gate",
        "long-press-link-preview-parity",
        "measure-text-as-windows",
        "nimbus-without-normandy",
        "no-background-traffic",
        "playwright-window-size",
        "pointer-lock-unadjusted",
        "popup-blocker-parity",
        "popup-covered-click",
        "popup-window-size",
        "release-rollouts",
        "screenshot-leaves-page",
        "search-service-init",
        "startup-size-hold-yields",
        "startup-size-no-resize-churn",
        "stock-gpu-parity",
        "stock-parity-probes",
        "system-font-size-windows",
        "tls-client-hello-parity",
        "tracking-protection-lists",
        "viewport-fractional-scale",
        "viewport-no-rdm",
        "video-frame-canvas-readback",
        "virtual-display-window-visible",
        "webauthn-uvpaa-macos",
        "webgl-headless-parity",
        "windows-crt-math",
        "windows-exe-manifest",
        "windows-keyboard",
        "windows-window-frame-headless",
    ),
}


def guard_env(binary: Path) -> Dict[str, str]:
    """The environment every guard runs in."""
    return {
        # The guards drive the browser through the installed camoucat driver,
        # which resolves the binary from this variable rather than a packaged install.
        # Guards and drivers from before the rename read the old name.
        "CAMOUCAT_EXECUTABLE_PATH": str(binary),
        "CAMOUFOX_EXECUTABLE_PATH": str(binary),
        # A guard writes to a pipe, which Python block-buffers; a guard killed at
        # the timeout lost every line still buffered, so a hang's log never said
        # how far it got.
        "PYTHONUNBUFFERED": "1",
    }


def gate_name(group: Optional[str]) -> str:
    """patch_guards for the whole set, patch_guards_<group> for one group."""
    return f"patch_guards_{group}" if group else "patch_guards"


def guards() -> List[Path]:
    """Every guard script. helpers.py is a library, not a guard."""
    return sorted(p for p in GUARD_DIR.glob("*.py") if p.name != "helpers.py")


def notes(output: str) -> List[str]:
    """A guard's NOTE: lines: what it wants on record even when it passes.

    A passing guard's output is otherwise dropped, so a timing guard whose
    result depends on the runner's CPU prints that CPU as a NOTE.
    """
    return [line.strip() for line in output.splitlines() if line.strip().startswith("NOTE:")]


def leftover_browsers(binary: Path) -> List[str]:
    """Processes of the browser still running after a guard, with CPU seconds.

    Guards share one runner. A browser a guard failed to close keeps its
    content processes -- and any spinning workers -- alive into every later
    guard, which then sees a slower machine than it was written for. On Linux
    those content processes run plugin-container, which sits beside the binary.
    """
    binary = binary.resolve()
    exes = {str(binary), str(binary.parent / "plugin-container")}
    ticks = os.sysconf("SC_CLK_TCK")
    found = []
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            if os.readlink(proc / "exe") not in exes:
                continue
            fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
        except OSError:
            continue
        cpu = (int(fields[11]) + int(fields[12])) / ticks
        found.append(f"pid {proc.name} cpu {cpu:.1f}s")
    return found


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--evidence-dir", type=Path, default=EVIDENCE_DIR)
    parser.add_argument("--timeout", type=int, default=600, help="per guard")
    parser.add_argument("--only", nargs="*", help="run only these guard names")
    parser.add_argument("--group", choices=sorted(GROUPS), help="run one group (default: all)")
    args = parser.parse_args(argv)

    from ._pytest import built_binary

    result = evidence.GateResult(gate=gate_name(args.group))
    binary = args.binary or built_binary()
    if not binary.exists():
        result.note(f"no built binary at {binary}")
        result.finish(evidence.ERROR).save(args.evidence_dir)
        return 1

    env = guard_env(binary)

    selected = [
        g for g in guards()
        if (not args.only or g.stem in args.only)
        and (not args.group or g.stem in GROUPS[args.group])
    ]
    if not selected:
        result.note("no guards found -- browser/tests/playwright/patches/ is empty or the filter matched nothing")
        result.finish(evidence.ERROR).save(args.evidence_dir)
        return 1

    failed: List[str] = []
    for guard in selected:
        proc = run([sys.executable, str(guard)], cwd=REPO_ROOT, env=env, timeout=args.timeout)
        outcome = evidence.PASS if proc.ok else evidence.FAIL
        result.record(f"patches/{guard.name}", outcome)
        if not proc.ok:
            failed.append(guard.name)
            tail = proc.combined().strip().splitlines()[-6:]
            result.note(f"{guard.name} failed ({proc.code}): " + " | ".join(t.strip() for t in tail))
            # The note keeps six lines; the job log gets all of it.
            log(f"  ✗ {guard.name} output:\n{proc.combined().strip()}")
        else:
            log(f"  ✓ {guard.name}")
            for note in notes(proc.combined()):
                log(f"    {note}")
        leftovers = leftover_browsers(binary)
        if leftovers:
            log(f"  {guard.name} left {len(leftovers)} browser processes running: {', '.join(leftovers)}",
                level="WARN")

    passed = len(selected) - len(failed)
    result.note(f"{passed}/{len(selected)} guards passed")
    status = evidence.PASS if not failed else evidence.FAIL
    result.finish(status).save(args.evidence_dir)
    return 0 if status == evidence.PASS else 1


if __name__ == "__main__":
    sys.exit(main())
