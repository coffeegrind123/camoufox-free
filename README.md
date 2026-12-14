# camoucat-pro-free

A fork of [Camoucat](https://github.com/daijro/camoucat), the Firefox build
that spoofs device fingerprints in C++. For what Camoucat is, its features and
how to build it, read [upstream's README](https://github.com/daijro/camoucat#readme).
This repository was named camoufox-free until upstream's rename; the old URLs
redirect here.

This fork follows upstream `main` and pins Firefox `159.0.1` / Camoufox `beta.35`
in [`browser/upstream.sh`](browser/upstream.sh). The current release is
[`v159.0.1-beta.35-cg.22`](https://github.com/coffeegrind123/camoucat-pro-free/releases/tag/v159.0.1-beta.35-cg.22),
built from [d46822f](https://github.com/coffeegrind123/camoucat-pro-free/commit/d46822f5f233cd55f1e1c9535b6715664c7b1677),
which includes upstream 85b24af60; `cg.21` stays published as the rollback.
Fixes are offered upstream when
appropriate.

> [!NOTE]
> Under development. Test a release against your own targets before relying on it.

## What this fork adds

### The launcher lives in this fork's camoucore

- **The launcher's record is camoucore's.** Upstream moved the Python and
  TypeScript launchers to [CamouBrowser/camoucore](https://github.com/CamouBrowser/camoucore)
  ([#1149](https://github.com/daijro/camoufox/pull/1149)). Every launcher
  change this fork made in its old `python/` and `typescript/` trees is
  ported to [coffeegrind123/camoucore](https://github.com/coffeegrind123/camoucore),
  and that repository's README, ["What this fork adds"](https://github.com/coffeegrind123/camoucore#what-this-fork-adds),
  is the record of the launcher side: launch options and defaults, fingerprint
  data, downloads, proxies, humanize and the CLI. Items below
  that also changed the launcher keep their browser half here.
- **The wrapper installs this fork's camoucore, by commit.** The `camoucat`
  wrapper in `packages/camoucat/` pins camoucore by git URL at one
  coffeegrind123/camoucore commit, never upstream's PyPI release, which ships
  telemetry and none of this fork's launcher changes. This fork's camoucore
  removed the telemetry (the wrapper drops its alias), upstream's MCP server
  with its SDK (so `camoucat mcp` is gone), and the Camouwolf (Chromium)
  launcher, which this fork does not maintain. `ci/driver-ref` names
  the same commit permanently, so CI tests the driver users install, and
  `python3 -m ci.release driver` and `ci/check_wrapper.py` fail when the two
  differ. The npm wrapper is not served: npm cannot install from a git
  subdirectory, so its camoucore pin would resolve upstream's registry package
  outside CI. ([44ace60](https://github.com/coffeegrind123/camoucat-pro-free/commit/44ace603f7d1eb65d08f5bcd40c652318557cd57), [f3f8384](https://github.com/coffeegrind123/camoucat-pro-free/commit/f3f838449e2f6f2d60270bfa87760aa5992a93cb), [384f154](https://github.com/coffeegrind123/camoucat-pro-free/commit/384f154cb65520663f802327fb30c4eda1222c5e))

- **The shared CI comes from this fork's camoucore, and `camoufox` stays
  silent.** Upstream moved the CI both browser repositories share into
  camoucore's `browser-ci/` (#1186); `ci/_bootstrap.py` fetches it from
  coffeegrind123/camoucore at `ci/browser-ci-ref`, where it checks this
  fork's wrapper rules. Upstream renamed the launcher (camoucore 0.8.0) and
  the browser (#1196) Camoucat, and this fork follows: the wrapper is
  `camoucat`, the binary `camoucat-bin`, the zip `camoucat-*.zip`. The old
  `camoufox` name still runs the same launcher and warns of no rename:
  `camoucore.camoufox` is always installed, and the top-level `camoufox`
  package is upstream's `packages/camoufox/`, made this fork's: silent, and pinned to
  this wrapper's own version, which no registry carries, so it never pulls
  upstream's `camoucat`.
  ([a903406](https://github.com/coffeegrind123/camoucat-pro-free/commit/a9034067325ca054fc2c25aabaa88fc17c0de0fb),
  [ce47a95](https://github.com/coffeegrind123/camoucat-pro-free/commit/ce47a95cca82560747c53137c02c87bcdfc10a17),
  [e223990](https://github.com/coffeegrind123/camoucat-pro-free/commit/e223990bd7a240e4327d3eeeab951361bb19c268), [4fe6b8b](https://github.com/coffeegrind123/camoucat-pro-free/commit/4fe6b8bd5a6a7dbf66f6fcdad08b4ffb532f5e47), [243a0fe](https://github.com/coffeegrind123/camoucat-pro-free/commit/243a0fea6942f9c363e3f6ed5cbda1813f3f0a32), [0fa1d08](https://github.com/coffeegrind123/camoucat-pro-free/commit/0fa1d08d93e14a71236e198c70e3c69a664abc34), [53e302a](https://github.com/coffeegrind123/camoucat-pro-free/commit/53e302a1a2054b4fcfc93ce2f178387b4422485b), [527b2c2](https://github.com/coffeegrind123/camoucat-pro-free/commit/527b2c2241e70cf63b95a3f035226efa078da201))

### Offered upstream, still open

- **uBlock Origin starts warm on a fresh profile.** Every launch is a fresh
  uBO install, which compiles all its lists for 10–25 s while its webRequest
  listener answers nothing, so a page's own requests stalled 9–17 s whatever
  `suspendUntilListsAreLoaded` says (upstream keeps that hold on too). The
  release now carries the selfie its own browser compiled, and a first run
  loads it as a long-used install does: ready in 2–4 s, no request held over
  2 s. It is saved into the profile, so a kept profile's next launch starts warm
  too. `suspendUntilListsAreLoaded` is also false in the bundled uBO's own
  defaults (there is no `policies.json`). The selfie is offered upstream as
  [#1159](https://github.com/daijro/camoufox/pull/1159), on upstream's own uBO defaults;
  the `suspendUntilListsAreLoaded` change stays here.
  ([dacdda3](https://github.com/coffeegrind123/camoucat-pro-free/commit/dacdda34ead3e11cfc94a10c25a06e4ebf127859), guard
  [ubo-seeded-start.py](browser/tests/playwright/patches/ubo-seeded-start.py),
  [fetch-ubo.py](browser/scripts/fetch-ubo.py), [41a9903](https://github.com/coffeegrind123/camoucat-pro-free/commit/41a9903048c011b9fc9aa38aa9786d72d922a94d), [2a48d607](https://github.com/coffeegrind123/camoucat-pro-free/commit/2a48d6072738d8ac47d428e34bbac130ae0735e2))
- **Network header fixes.** Accept-Language and per-scheme Accept-Encoding
  stay coherent; DNT and context locale are stable across navigation, and
  `navigator.doNotTrack` gives only stock's values, `"1"` or `"unspecified"`
  (a configured `"0"` reached the page as is). The
  locale, Accept-Language and Accept-Encoding parts are offered upstream as
  [#1158](https://github.com/daijro/camoufox/pull/1158); the DNT part stays here.
  ([f5692e9](https://github.com/coffeegrind123/camoucat-pro-free/commit/f5692e90c05ae1859cf15f3433209c05d473d163), [8f6c776](https://github.com/coffeegrind123/camoucat-pro-free/commit/8f6c776c6c5e30d25888f37481e8c09d809560ed), [6c25aee](https://github.com/coffeegrind123/camoucat-pro-free/commit/6c25aeeb2acbe354635ad24d25d7e23d7c7d0609), [e2ae244](https://github.com/coffeegrind123/camoucat-pro-free/commit/e2ae244bf253b50019fd1174c53e1ce4cd5b7aba))
- **A failed-jobs rerun can turn the tests green.** `download-artifact` keeps
  the same-named artifact with the highest id, which need not be the newest
  attempt's, so the Summary could read a rerun job's earlier failure. Each
  `results-*` artifact now names its attempt. Offered upstream as
  [#1157](https://github.com/daijro/camoufox/pull/1157).
  ([cc695e36](https://github.com/coffeegrind123/camoucat-pro-free/commit/cc695e368b9e6aa39fa029bbab4470ea0fc34cb3))

### Other browser fixes

- **Launcher prefs apply before Firefox freezes its read-once prefs.** The
  launcher's per-identity prefs (`CAMOU_PREFS_*`) were applied by
  `camoufox.cfg`, but autoconfig runs after the JS engine starts, and a
  `mirror: once` pref read by then keeps its default: on an unpackaged build a
  Windows identity on Linux lacked `GPUDevice.importExternalTexture`. libpref
  now applies them right after `user.js`; `startup-prefs.py` checks a once pref
  against a control launch.
  ([cefea67](https://github.com/coffeegrind123/camoucat-pro-free/commit/cefea678a0412524c19dfba2157ce54b400664c9))
- **A configured position follows the permission.** With `geolocation:*` set,
  every request was answered at once while `permissions.query` still read
  "prompt", which stock Firefox never does. Now a page gets the position where it
  has the geolocation permission, and otherwise the request waits for the user,
  as in stock; the OS location setting is not asked about.
  ([a885e79](https://github.com/coffeegrind123/camoucat-pro-free/commit/a885e7974eb2b660251fbd480101b2d774bab1e8), guard
  [geolocation-permission.py](browser/tests/playwright/patches/geolocation-permission.py))
- **A key pressed once on a busy page sends one keydown.** The repeat delay
  started when the keydown command arrived, so a page busy over 500 ms in its
  keydown got a repeat before the release. It now starts once the keydown has
  been handled. Ported from lang315's
  [a878b04](https://github.com/lang315/camoufox/commit/a878b040690b232c656412f750ffbc5fd9d2c549).
  ([83d972a](https://github.com/coffeegrind123/camoucat-pro-free/commit/83d972a7f1729d969e787fd6cbc47fccd2768f9a), guard
  [driven-key-repeat.py](browser/tests/playwright/patches/driven-key-repeat.py))
- **Humanized delays never pile up on their bounds.** A delay drawn outside
  its range was clamped onto the bound, so up to 17% of hover dwells were exactly
  60 or 240 ms and 8% of key intervals exactly 80 ms. Out-of-range draws are
  drawn again. Ported from lang315's
  [2c84114](https://github.com/lang315/camoufox/commit/2c841145054c3c155c6fae60a0c1752598db9cd8).
  ([676a50e](https://github.com/coffeegrind123/camoucat-pro-free/commit/676a50ea330da50ea759ac59562e98b3e73e6b08))
- **The browser's own traffic stays on one context proxy.** With proxies on
  contexts only, the shared push connection and update checks took the newest
  proxied context's proxy, so they moved between proxies as contexts opened and
  closed. The first proxied context now carries them for the browser's life.
  Ported from upstream's open
  [#1140](https://github.com/daijro/camoufox/pull/1140), browser part. ([1ad1d06](https://github.com/coffeegrind123/camoucat-pro-free/commit/1ad1d063f89d91dd1872e2999c68a761a094dcbe))
- **`document.lastModified` and XSLT dates use the claimed time zone.** Both
  formatted the wall clock in the host's zone while `Date` and `Intl` read the
  claimed one. Ported from introvert's
  [50a3d6b](https://github.com/introvert/camoufox/commit/50a3d6ba6b26c4be5c61e50734532607b5b5a5ab)
  (upstream [#1135](https://github.com/daijro/camoufox/pull/1135), open).
  ([8c4acdb](https://github.com/coffeegrind123/camoucat-pro-free/commit/8c4acdb51d6e1cf6dd431057df1e650e3ee3ab8b), guard
  [timezone-local-time.py](browser/tests/playwright/patches/timezone-local-time.py))
- **uBlock Origin leaves Firefox's speculative loading at stock.** Its default
  turned off prefetch, DNS prefetch and preconnect a few seconds after launch,
  so `rel=prefetch` and `rel=preconnect` stopped reaching the network. Ported
  from lang315's [d116e21](https://github.com/lang315/camoufox/commit/d116e21a41c18eb41649a8c6d3a9ff7603f92882). ([bd21c85](https://github.com/coffeegrind123/camoucat-pro-free/commit/bd21c852f730d37e16a0553eb0629c7c08c2fa5f), guard
  [ubo-speculative-loading.py](browser/tests/playwright/patches/ubo-speculative-loading.py))
- **A spoofed voice's `end` reports the time that passed.** It carried the
  length formula's value (exactly 2 s for 25 characters) even when the end came
  late, where a real voice reports the time since `start`. Ported from lang315's
  [b4d17b8](https://github.com/lang315/camoufox/commit/b4d17b8659ff9be8dcbaa69bd067740731905c8d). ([347b546](https://github.com/coffeegrind123/camoucat-pro-free/commit/347b54646ad2c44571d2c234d9668f255e686732), guard
  [spoofed-voice-speaks.py](browser/tests/playwright/patches/spoofed-voice-speaks.py))
- **`Infinity % 2` gives Windows' NaN under a Windows identity.** It gave the
  negative NaN an invalid x86 operation makes; stock 159.0.1 on Windows reads
  the positive one (the CRT's `fmod`). Ported from lang315's
  [769adc3](https://github.com/lang315/camoufox/commit/769adc35689f014f140cb0ebede310883483595c).
  ([b8bd655](https://github.com/coffeegrind123/camoucat-pro-free/commit/b8bd655f3952f2484f7cc1ba9fdf8a4493505a65), guard
  [windows-crt-math.py](browser/tests/playwright/patches/windows-crt-math.py))
- **A request redirected off HTTP no longer keeps its page alive.** A request
  redirected to a `moz-extension:` resource (uBO's surrogates, SmartBlock shims)
  stayed tracked for the browser's life. Ported from introvert's
  [32b6ac9](https://github.com/introvert/camoufox/commit/32b6ac9e4eccb24c5943ed0a24ff4f848f5164d5)
  (upstream [#1147](https://github.com/daijro/camoufox/pull/1147), open).
  ([dac026b](https://github.com/coffeegrind123/camoucat-pro-free/commit/dac026ba3fbfa73bc0417bc0dbdc9fd1233695a7), guard
  [closed-page-released.py](browser/tests/playwright/patches/closed-page-released.py))
- **Computing as another CPU takes about the host's time.** With
  `general.cpu_identity` naming the other x86 vendor or ARM64, canvas, Web
  Audio and Opus give that CPU's bits, which a page could tell apart by timing
  when the emulation ran slower: up to 87x for ARM64 blends. Skia's AArch64
  code now runs at AVX2 width with vector forms of the emulated NEON helpers,
  and the other vendor's RCPPS/RSQRTPS are vector table reads; Intel's rcp is
  computed (each table entry is 1/c at its interval's midpoint, rounded to
  2^-13). The `cpu-emulation-timing` guard holds every operation within 1.5x
  of the host as ARM64 (1.75x for color-dodge and color-burn) and 3x as the
  other vendor, on GitHub's Intel and AMD runners.
  ([#40](https://github.com/coffeegrind123/camoucat-pro-free/pull/40), guard
  [cpu-emulation-timing.py](browser/tests/playwright/patches/cpu-emulation-timing.py))

- **Large per-context values cross content processes.** Firefox does not sync a
  string pref over 4 KiB. Font and voice lists over 3 KiB are stored in chunks
  and reassembled from a generation header, so every content-process page and
  worker sees the context's own lists. A context font list replaces the launch
  list instead of intersecting it. ([efcb4c6](https://github.com/coffeegrind123/camoucat-pro-free/commit/efcb4c6c192dc20228995625616661a943f00ce3))
- **A context keeps voice names that hold a comma.** A context's voice list
  was passed comma-separated, and Windows names hold commas ("Microsoft Hanhan -
  Chinese (Traditional, Taiwan)"), so one such name emptied the context's whole
  voice list. It is one name per line now. Ported from introvert's
  [17e739f](https://github.com/introvert/camoufox/commit/17e739f9b2cf15d56742f2d196da636df13d1db6).
  ([patch](browser/patches/speech-voices-spoofing.patch), guard
  [context-voice-names.py](browser/tests/playwright/patches/context-voice-names.py))
- **Context identity and proxy settings stay isolated.** Proxy credentials are
  isolated per container/private context, and a context's exit-IP lookup goes
  through its proxy with those credentials. Context viewports are bounded by
  the shared launch window.
  ([a89eee3](https://github.com/coffeegrind123/camoucat-pro-free/commit/a89eee3b313f48e0adb38b5dc75cafe004589062))
- **Re-setting a context's proxy keeps its storage.** Dropping the old
  proxy's cached login went through Gecko's "forget this context's data"
  signal, so the page lost its sessionStorage and push subscriptions
  mid-session. Only the proxy auth cache is cleared now, on a topic of its own.
  ([66cb54c](https://github.com/coffeegrind123/camoucat-pro-free/commit/66cb54c5cd402ff25720d7b53705a6ef4aff3f46))
- **A proxy set through prefs resolves names at the proxy.** Upstream's #997
  removed `network.proxy.socks_remote_dns`, so a SOCKS proxy given in
  `firefox_user_prefs` (or a system proxy) would resolve DNS on the host.
  ([camoufox.cfg](browser/settings/camoufox.cfg), [2a48d607](https://github.com/coffeegrind123/camoucat-pro-free/commit/2a48d6072738d8ac47d428e34bbac130ae0735e2))
- **A GPU-less Linux host still claims a drawn GPU.** Upstream's #1006 makes a
  Linux identity on a host that renders in software report `llvmpipe`. Not
  taken until the public detectors are compared on both.
  ([2a48d607](https://github.com/coffeegrind123/camoucat-pro-free/commit/2a48d6072738d8ac47d428e34bbac130ae0735e2))
- **Per-context locale follows every scope.** A context's locale reaches
  `Intl`, `navigator.languages`, Accept-Language q-values, isolated worlds,
  dedicated/shared/service workers, AudioWorklets, requests without a browsing
  context, and built-in strings. Changing one context does not overwrite the
  launch locale or another context. Ported from introvert's
  [2829c78](https://github.com/introvert/camoufox/commit/2829c78ef4193887f98f7c969754d62a4bac109c),
  [e27d15e](https://github.com/introvert/camoufox/commit/e27d15eec319ea1185f326f837aeba70949b5a99),
  [9e3303c](https://github.com/introvert/camoufox/commit/9e3303c168aa3f5599f52f3252ac62951a8af471)
  and [31e3da8](https://github.com/introvert/camoufox/commit/31e3da8ef448ed876b5161e6a6dfe9af370b82ce).
  ([1bd1dc3](https://github.com/coffeegrind123/camoucat-pro-free/commit/1bd1dc3c2d263bff41abcbb07d50f965129d3e5c), [a173ea1](https://github.com/coffeegrind123/camoucat-pro-free/commit/a173ea1673b0f9af17ab645b337f687c1ea79c4f))
- **A context lists and speaks with its own voices** (a Linux context its speech-dispatcher grid, inside any launch). A context's voices only
  filtered the voices the launch registered, so a de-DE context in an en-US
  Windows launch listed no German voice, where a German Windows lists its
  language pack's. Contexts now draw their voices for their locale, the
  launchers pass every voice of the manifests as `voices:pool`, and the
  browser shows each context the voices it lists, in its order. Pages of a
  context without a list still see only the launch's voices, and an utterance
  is matched only among the voices its page can list. Ported from introvert's
  [4de36ca](https://github.com/introvert/camoufox/commit/4de36ca1b3e1b544368a31a3617f896a9b7951d9)
  and [17e739f](https://github.com/introvert/camoufox/commit/17e739f9b2cf15d56742f2d196da636df13d1db6).
  (guard [context-voice-pool.py](browser/tests/playwright/patches/context-voice-pool.py))
- **A pinned viewport does not deadlock.** A config that pins
  `window.innerWidth`/`innerHeight` no longer deadlocks viewport updates.
  ([1fcfad6](https://github.com/coffeegrind123/camoucat-pro-free/commit/1fcfad6245cf91797d80d3943903cbf46ec3b017))
- **A context reports its own GPU's WebGL limits.** A `NewContext` that claimed
  another GPU named that GPU in `UNMASKED_RENDERER_WEBGL`, but its
  `getParameter` limits, `getSupportedExtensions()` and
  `getShaderPrecisionFormat()` stayed the launch GPU's, a pairing no real device
  reports. `setWebGLConfig` gives each context its GPU's tables, in pages,
  iframes and workers, and both launchers send them; upstream's
  [#888](https://github.com/daijro/camoufox/pull/888) lookup reads only the
  launch's tables. Ported from introvert's
  [a44e6d1](https://github.com/introvert/camoufox/commit/a44e6d15fa0ce6df438615434d0b12ee5cdd4490).
  (guard [context-webgl-tables.py](browser/tests/playwright/patches/context-webgl-tables.py))
- **Font aliases only where the claimed OS resolves them.** The font bundle
  added every fonts.conf alias to every base and to the essential floor, so
  every macOS draw reported names whose absence marks newer macOS versions,
  and every Linux draw reported Calibri and Cambria without their
  metric-compatible targets. A base now carries an alias only where that OS
  version resolves it, and the essential floor is what every base shares.
  Ported from introvert's
  [d44921e](https://github.com/introvert/camoufox/commit/d44921e7e8103486aa8ef1232edee1ce5089d3e9).
  ([ae1f515](https://github.com/coffeegrind123/camoucat-pro-free/commit/ae1f51504418287b2f8dbedc4650073f72e48207))
- **A Windows or macOS identity's window frame measures as stock's.** A page
  can measure the frame around its content area (`outerWidth - innerWidth`,
  `mozInnerScreenX - screenX`), and it came from the host: GTK's 86x192 under
  XWayland, with the content 43,149 into the window, where stock Firefox on
  Windows measures 16x93 and 8,85. A page now reads the real content area plus
  the claimed OS's frame at its display scale, in a cross-site iframe too, and
  no frame in fullscreen. A Windows identity drawn maximized reports the
  maximized outer size (the available area plus the borders, at minus the
  border), as does a caller's geometry already in that form, and a window
  maximized later goes back to the identity's size. ([patch](browser/patches/window-sizing-claimed-os.patch),
  [zz-window-presentation.patch](browser/patches/zz-window-presentation.patch),
  [3924094](https://github.com/coffeegrind123/camoucat-pro-free/commit/39240942ecd1e20088209001414b64a1d621d4b5), guard
  [window-sizing-claimed-os.py](browser/tests/playwright/patches/window-sizing-claimed-os.py))
- **Screen coordinates hold where the window manager won't move the window.**
  Upstream's #997 moves the real window to the identity's position and reports
  the real one. Where the window manager places the launch's window elsewhere,
  `window.screenX/Y`, `mozInnerScreenX/Y` and event `screenX/Y` still report
  the identity's position, consistently; a popup a page opened reports where it
  really is. The getter costs what stock's does (getter-cost-parity.py).
  ([031108e](https://github.com/coffeegrind123/camoucat-pro-free/commit/031108e0ed85469d834a9847bb5edcc17a4fcd84), [2a48d607](https://github.com/coffeegrind123/camoucat-pro-free/commit/2a48d6072738d8ac47d428e34bbac130ae0735e2), [96e66d86](https://github.com/coffeegrind123/camoucat-pro-free/commit/96e66d86794e3652134a30eec73e9bc164aebfbd), guard
  [window-screen-origin.py](browser/tests/playwright/patches/window-screen-origin.py))
- **A spoofed WebGL limit costs what stock's does.** Upstream's #997 code
  fetched the context's tables and scanned the 31 limits stock asks the host for
  on every `getParameter` of a limit, so `MAX_TEXTURE_SIZE` took 12 ns against
  stock's 8 ns in every session, 0.36 of an untouched getter against stock's
  0.25. A cached answer now returns first, and the host-fetched limits are a
  switch; the cache holds the finished value and whether stock asks the host,
  so nothing is decided per call. On one runner: stock 12-13 ns, cg.17 15-16,
  now 14-15, the same ~2 ns every getter costs over stock there (0.27 of an
  untouched getter against stock's 0.25). Upstream merged the switch in
  [#1062](https://github.com/daijro/camoufox/pull/1062); the cached value is
  the fork's. ([PR #47](https://github.com/coffeegrind123/camoucat-pro-free/pull/47), [1538445d](https://github.com/coffeegrind123/camoucat-pro-free/commit/1538445d7eefc5c3270cd8b49588f3e5a2180f9e), [1849de26](https://github.com/coffeegrind123/camoucat-pro-free/commit/1849de26e87dde339678b9d1ea7aec8e53b96d46))
- **Humanized moves report like a 125 Hz mouse.** They were resampled to
  60 Hz, but `pointerrawupdate` and `getCoalescedEvents()` show every report:
  stock under a real mouse shows about two per frame, 8 ms apart, humanize one,
  16 ms apart. Steps now go out at 125 Hz on their due time.
  ([e5dc64a](https://github.com/coffeegrind123/camoucat-pro-free/commit/e5dc64a9c4270e5db81dbf65b0471f3ea3142411))
- **A driven move off the page leaves where it goes.** `page.mouse.move()` to a
  point outside the viewport reported every exit at the window's top-left
  corner, (0, -85) for a Windows identity. It now leaves where it crosses, as
  stock does. ([9d0c36e](https://github.com/coffeegrind123/camoucat-pro-free/commit/9d0c36e88ee10abab1480e5fc472463913cea5e7), guard
  [driven-exit-point.py](browser/tests/playwright/patches/driven-exit-point.py))
- **A drag follows the claimed OS.** Juggler emulated GTK's drag for every
  identity. A Windows identity's drag now keeps hover on the source until the
  drop and fires `drag`/`dragover` on Windows' timer while the button is held,
  as stock 159 on Windows 11 does; macOS gets its own.
  ([14e0b87](https://github.com/coffeegrind123/camoucat-pro-free/commit/14e0b874da20bda313b9c16e3dc65af07c8d7fbb), guard
  [driven-drag-windows.py](browser/tests/playwright/patches/driven-drag-windows.py))
- **A context's language list keeps its first entry as the locale.** Given
  Playwright's `locale="de, en-US, en"`, a context reported the list in
  `navigator.languages` and Accept-Language, but every place that reads a
  locale took the whole list: Intl fell back to en-GB in pages and workers, and
  realm overrides read `de` for `de-DE, de, …`. The first entry is now the
  locale wherever one is read, and built-in strings are negotiated from the
  whole list. Ported from introvert's
  [4e1dde8](https://github.com/introvert/camoufox/commit/4e1dde86f5cfd8eb24afedef189ac976fed8df75).
  ([patch](browser/patches/zzz-context-locale.patch), guard
  [context-locale-follows.py](browser/tests/playwright/patches/context-locale-follows.py))
- **No resize events at startup at a fractional scale.** The startup size hold
  measured in CSS pixels and overshot at 125%, so a headless Windows identity
  fired about 170 resize events in its first seconds and ended a pixel off;
  stock fires none. It now sizes in device pixels.
  ([de3889631](https://github.com/coffeegrind123/camoucat-pro-free/commit/de38896312167968b216da0f8d95290721b8d768), guard
  [startup-size-no-resize-churn.py](browser/tests/playwright/patches/startup-size-no-resize-churn.py))
- **Bottom-row moves reach the page at a fractional scale.** A move could land on
  the device row past the content's edge, on chrome, and the page never saw it
  (up to 12 of 12 at 125%). Moves now stay inside the content.
  ([905c36b59](https://github.com/coffeegrind123/camoucat-pro-free/commit/905c36b59e13ac6fc8f877e7967b248fa98689e2), guard
  [mouse-boundary-sweep.py](browser/tests/playwright/patches/mouse-boundary-sweep.py))
- **Clicks in place count as Windows counts them at high scale.** At 250% and
  300% a click in place hopped 2 device pixels, outside Windows' double-click
  box, so repeated clicks counted 1, 2, 3, 4 instead of 1, 2, 3, 2, 3. An
  in-place step now moves one device pixel.
  ([b2f73bc06](https://github.com/coffeegrind123/camoucat-pro-free/commit/b2f73bc06cda263a7359c69272d7097660d81135), guard
  [driven-click-count.py](browser/tests/playwright/patches/driven-click-count.py))
- **A covered canvas's VideoFrame is the placeholder.** With the canvas cover on,
  `VideoFrame.copyTo()` of a canvas, OffscreenCanvas or ImageBitmap returned the
  real pixels while `getImageData` gave the placeholder (daijro/camoufox#1133).
  ([780373c72](https://github.com/coffeegrind123/camoucat-pro-free/commit/780373c72f811cdbb15590faaa05769386d4149d), guard
  [video-frame-canvas-readback.py](browser/tests/playwright/patches/video-frame-canvas-readback.py))
- **WebAuthn client capabilities follow the claimed OS.**
  `PublicKeyCredential.getClientCapabilities()` answered from the build's
  platform: 4 values wrong under a Windows identity, 6 under macOS
  (daijro/camoufox#1124).
  ([5cdd8c661](https://github.com/coffeegrind123/camoucat-pro-free/commit/5cdd8c6614550ab71650201b2c5b16a7461b7604), guard
  [webauthn-claimed-os.py](browser/tests/playwright/patches/webauthn-claimed-os.py))
- **A page cannot use more of WebGL than the identity claims.** Every WebGL
  call was validated against the host's GL, so an identity claiming lower limits
  than the host could allocate, link and draw past them. The claimed limits now
  travel with the context's creation and the host enforces them, and
  `WEBGL_provoking_vertex` works under a Windows or macOS identity. A listed
  extension the host cannot back is refused instead of crashing the browser
  (a Windows identity's `provokingVertexWEBGL()` on Linux closed it).
  ([302cde2a0](https://github.com/coffeegrind123/camoucat-pro-free/commit/302cde2a023137c55449c82d2008369c664be705), guard
  [webgl-claimed-limits-enforced.py](browser/tests/playwright/patches/webgl-claimed-limits-enforced.py))
- **Ubuntu 24.04 identities have Bitstream Charter and Courier 10 Pitch.** A
  24.04 desktop installs `xfonts-scalable`, whose Type 1 faces no Linux identity
  had. The fork's `font-bundle-cf1` adds them (upstream's v1 otherwise), and the
  `ubuntu2404` base claims them; 26.04 does not install the package. They leave
  again with Firefox 161, which drops Type 1 (daijro/camoufox#1148).
  ([1b2d88c0f](https://github.com/coffeegrind123/camoucat-pro-free/commit/1b2d88c0f0a63aeb46f142bbe54469904840207e))
- **WebGL answers as the claimed device where a page reads no pixel.** A
  claim above the host's limit stayed the host's: every Windows identity on
  llvmpipe refused 8 multisample samples. Sample counts (the format list, the
  rounding a request gets, the largest accepted) now answer as the claimed
  device, measured on stock Windows Firefox, and links are held to the claimed
  transform-feedback and uniform-block limits. A Windows identity also refuses
  to capture an array varying, as ANGLE does, with ANGLE's log text. The
  build lists `MAX_SAMPLES` under `webglEmulatedLimits` in `capabilities.json`,
  so the launcher stops refusing devices whose sample count is above the host's.
  ([e0d630b56](https://github.com/coffeegrind123/camoucat-pro-free/commit/e0d630b56f62a5c941c0b4b20c7b5a7f4a16b35d), guard
  [webgl-emulated-limits.py](browser/tests/playwright/patches/webgl-emulated-limits.py))
- **A Windows identity's failed links read as ANGLE's.** Every Windows
  Firefox links WebGL through ANGLE, which refuses some programs in its own
  words; on another host the driver's words (Mesa's) reached
  `getProgramInfoLog()`. ANGLE's link checks now run first for a Windows
  identity, in its order and text: 40 programs log as on stock Windows. The
  sampler limit per stage holds for every identity (17 linked under a claim of
  16), a Linux one refused in Mesa's words. Varyings are packed as ANGLE packs
  them, so a program that fits the host's rows but not Windows' 30 is refused
  with ANGLE's message, naming the varying ANGLE's sort names.
  ([1e15a7656](https://github.com/coffeegrind123/camoucat-pro-free/commit/1e15a7656c539212db47fee330136f35994405ab), [cedc1ab49](https://github.com/coffeegrind123/camoucat-pro-free/commit/cedc1ab4931ef63fb0929987d01cc5e7dc0f7236), guard
  [webgl-links-as-angle.py](browser/tests/playwright/patches/webgl-links-as-angle.py))
- **WebGL captures as much transform feedback as the claimed device.** Mesa's
  llvmpipe takes 64 interleaved components; recorded Windows devices capture
  120 and Linux ones up to 128, so on a host rendering WebGL in software their
  programs failed to link. The Linux x86_64 build ships a llvmpipe built to
  take 128 (release asset `mesa-llvmpipe-26.3.1-cf3`, Mesa 26.3.1 with the
  patches in `browser/mesa/`), and the launcher loads it only where the host
  renders in software.
  Captured values match stock Windows Firefox component for component.
  ([fec1827b4](https://github.com/coffeegrind123/camoucat-pro-free/commit/fec1827b44cbcf22305e3c05e467d435d44975da), [bec6a1514](https://github.com/coffeegrind123/camoucat-pro-free/commit/bec6a15146a4b75a8274796baf4b8d842b227a71), [d600da5e7](https://github.com/coffeegrind123/camoucat-pro-free/commit/d600da5e7c655f7a5a324515d8d658d4e3da0c15), [ad9978dcc](https://github.com/coffeegrind123/camoucat-pro-free/commit/ad9978dcc8c51ecbc72fece3de153485eca3b8c1), [afa6c52e7](https://github.com/coffeegrind123/camoucat-pro-free/commit/afa6c52e7e3275e24b3095fb3c65183dc4c521b6), guard
  [webgl-transform-feedback-capacity.py](browser/tests/playwright/patches/webgl-transform-feedback-capacity.py);
  loader in [camoucore#21](https://github.com/coffeegrind123/camoucore/pull/21))
- **WebGL points and viewports reach as far as the claimed device's.** Mesa's
  llvmpipe caps the viewport at 16384 and points at 256 pixels; recorded
  Windows devices take 32767 and 1024, so on a host rendering WebGL in
  software a large point or viewport drew smaller than on the claimed device,
  which an occlusion query shows without reading a pixel. The bundled
  llvmpipe (release asset `mesa-llvmpipe-26.3.1-cf3`) takes 32768 and 8191,
  surfaces stay at 16384, and the browser holds both to the identity's claim,
  as stock Windows Firefox does.
  ([ea99df84a](https://github.com/coffeegrind123/camoucat-pro-free/commit/ea99df84a558be1d3748b7e5fc7328cbc295e3ea), [4c4d0c489](https://github.com/coffeegrind123/camoucat-pro-free/commit/4c4d0c48983ae092d6dce5ea6facfbe68ac4b92b), guard
  [webgl-viewport-point-limits.py](browser/tests/playwright/patches/webgl-viewport-point-limits.py))

### Kept here after upstream declined

#### Rendering as the claimed OS

For an identity whose OS is not the host's. Declined in
[#896](https://github.com/daijro/camoufox/pull/896): upstream's stated reason
is that rendering text, colours and codecs as an OS other than the host's is
out of scope for that repository.

- **Per-script font fallback** follows the claimed OS's tables and `font.*`
  defaults, so Thai, emoji, Mongolian and other scripts draw with the faces
  stock Firefox uses there. Where stock's Windows table names a face Windows 10
  and 11 no longer ship (Lao UI, Euphemia), the face Windows' own system
  fallback draws follows it (Leelawadee UI, Gadugi). ([7c8e6a9](https://github.com/coffeegrind123/camoucat-pro-free/commit/7c8e6a9d8b3312846c26fe8e31984c10a1d3d6c6))
- **DirectWrite line metrics** for a Windows identity (`fonts:metrics`), so
  line boxes match Windows instead of FreeType. ([c8cd204](https://github.com/coffeegrind123/camoucat-pro-free/commit/c8cd20423c9640bbb381fc33a293c33ccbbddadf), [6023d01](https://github.com/coffeegrind123/camoucat-pro-free/commit/6023d01bd194ad38e1fae7a3660c0c02d5c200fa))
  Glyph advances and boxes too: each glyph measures by its design advance and
  outline box, unsnapped, as DirectWrite measures it, so `measureText()` reads
  as on stock Windows (FreeType's pixel-snapped boxes showed through the canvas
  cover). ([97466e8](https://github.com/coffeegrind123/camoucat-pro-free/commit/97466e8e8eb99c88dbfb15ff59314454ace05784), guard
  [measure-text-as-windows.py](browser/tests/playwright/patches/measure-text-as-windows.py))
- **DirectWrite glyph rendering** for a Windows identity's canvas text
  (`fonts:raster`): DirectWrite's mode choice, TrueType interpreter rules,
  scan converter with dropout control, and Skia mask gamma, so glyph pixels
  equal stock Windows Firefox's instead of FreeType's. ([c87d513](https://github.com/coffeegrind123/camoucat-pro-free/commit/c87d513442819ea55811d5d1b9aaa83b450d6809), [57cc375](https://github.com/coffeegrind123/camoucat-pro-free/commit/57cc375a338260f4cf99490b260f884ce4360757), [485796f](https://github.com/coffeegrind123/camoucat-pro-free/commit/485796f5aa7b06aca7165891655ef654d7ae4b56), [5af32b8](https://github.com/coffeegrind123/camoucat-pro-free/commit/5af32b85cfe7cf46d53600cd14b8e0696374ff4e), [bada081](https://github.com/coffeegrind123/camoucat-pro-free/commit/bada0817aedbe4aa377773502d64bc8777234e01), guard
  [canvas-glyphs-as-windows.py](browser/tests/playwright/patches/canvas-glyphs-as-windows.py))
- **macOS UCS4 cmaps** are read for a macOS identity, so Geneva, Apple Symbols
  and Heiti render instead of sitting unused in the font list. ([82092da](https://github.com/coffeegrind123/camoucat-pro-free/commit/82092dac9937b7d87fd62cd64c84a4197f32ee0b))
- **Codecs:** `canPlayType()` and `mediaCapabilities.decodingInfo()` both
  answer as the claimed OS, with Windows' hardware codecs. ([8fa6bd8](https://github.com/coffeegrind123/camoucat-pro-free/commit/8fa6bd86d751734ce2bd209aab4e01392aa7580e))

#### Other declined changes

- **`gpu_passthrough=True`.** A Linux container on Windows can render on the
  host's real GPU through WSL's D3D12 driver while claiming Windows Firefox on
  that GPU. The canvas stays uncovered, and WebGPU reports Windows' adapter
  limits. Declined in [#890](https://github.com/daijro/camoufox/pull/890):
  upstream's stated reason is that Mesa GL over D3D12 with FreeType draws
  differently from Windows' ANGLE and DirectWrite, and it asks for pixel
  comparisons against real Windows machines on the same GPU. ([aaf96d7](https://github.com/coffeegrind123/camoucat-pro-free/commit/aaf96d7a94641757d88fff876dcd8b17d13b689a), [f7c27c8](https://github.com/coffeegrind123/camoucat-pro-free/commit/f7c27c8681e55480b6f3f434b7a2e0e3a535598d))
- **`humanize=True` stays in the browser.** Upstream's
  [#1000](https://github.com/daijro/camoufox/pull/1000) moved humanization into
  the driver ([myuri](https://github.com/JWriter20/Myuri)) and removed the
  in-browser engine. Measured against it on a Linux identity (10 browsers each):
  both deliver moves at the page's refresh ticks, but myuri keeps every point
  inside the viewport, so its cursor never leaves the page (no `mouseout` in
  10 of 10 moves past the top edge). The fork keeps the engine for
  `humanize=True` or a number, with what upstream no longer has:
  - a page's first move comes in from the toolbar, just inside the top edge,
    not out of (0, 0) ([PageHandler.js](browser/additions/juggler/protocol/PageHandler.js));
  - a curve leaves the page on its next sample, one stock step past the edge,
    also at 105% text scale; upstream's
    [#1026](https://github.com/daijro/camoufox/pull/1026) put every exit 3px
    straight across. The stock bounds were offered in
    [#1029](https://github.com/daijro/camoufox/pull/1029), which JWriter20
    closed as superseded by #1000, suggesting recorded exits belong in myuri's
    own tests ([MouseDispatch.js](browser/additions/juggler/input/MouseDispatch.js),
    [91b0957c](https://github.com/coffeegrind123/camoucat-pro-free/commit/91b0957c2c3d735620dd9381e84b6672dff59423),
    [d5945faf](https://github.com/coffeegrind123/camoucat-pro-free/commit/d5945fafb2de243c59b82801ecab99c315a58093));
  - a move to a point outside the page follows a path and leaves where it
    crosses the edge, not in one jump ([5dc53a5f](https://github.com/coffeegrind123/camoucat-pro-free/commit/5dc53a5f341f9b5274ffe9d9cdf24848a69c4413));
  - the check that moves arrive at refresh ticks, which upstream merged in
    [#978](https://github.com/daijro/camoufox/pull/978) and deleted with #1000.

  A per-channel dict (`myuri()`, `raw()`) runs upstream's driver engines
  instead. The launcher then sets `humanize:driver`, and the browser drops its
  own click hold, double-click gap, hover dwell and wheel-notch pacing, so the
  driver's timing gets no second layer. ([6d6892ed](https://github.com/coffeegrind123/camoucat-pro-free/commit/6d6892ede95b5997be5aed345b6e3b8995249d0a), guards
  [humanize-mouse-trajectory.py](browser/tests/playwright/patches/humanize-mouse-trajectory.py),
  [driven-input-driver-mode.py](browser/tests/playwright/patches/driven-input-driver-mode.py))
- **`humanize_engine="mousecrack"`.** A second cursor engine, using
  [mousecrack](https://github.com/puffinsoft/mousecrack)'s trained network.
  Cursory stays the default. Declined in
  [#900](https://github.com/daijro/camoufox/pull/900): upstream would rather
  have one humanize engine, and by that PR's numbers Cursory was the more human
  of the two. ([529a730](https://github.com/coffeegrind123/camoucat-pro-free/commit/529a730125862d65dd6085e05c398ae9bd2aabb4))
- **First humanized move** starts just inside the page's top edge, not at
  (0, 0). Left out of [#900](https://github.com/daijro/camoufox/pull/900):
  upstream's stated reason is that it changes Cursory's default for everyone
  and its entry point comes from chosen constants rather than recorded data.
  ([33f01dc](https://github.com/coffeegrind123/camoucat-pro-free/commit/33f01dc5cacc9cc58aa1cf0e41a132a7e001ae9c))
- **Fontconfig memo keyed by context.** One context's font allow-list no longer
  answers for other contexts in the same content process. Declined in
  [#942](https://github.com/daijro/camoufox/pull/942) because Firefox 158 gives
  each context its own content-process pool, so the leak cannot occur there;
  measured here as well (three contexts, three processes on 158). Kept as a
  defence should a later Firefox share the pools again. ([6950149](https://github.com/coffeegrind123/camoucat-pro-free/commit/6950149e920820710122e176ab66bd14d66db4c4))
- **Storage puts sync from the main thread.** Left out of
  [#802](https://github.com/daijro/camoufox/pull/802), whose read side upstream
  merged: upstream's stated reason is that a worker starting before its
  process's main thread has used the storage would broadcast the launch-wide
  timezone fallback to every process. ([b481348](https://github.com/coffeegrind123/camoucat-pro-free/commit/b481348b58bf4a6b6bcd4f59a7f348fe32720212))

### Build, releases and defaults

- **The sundial stealth check is off.** It opens each build on a detection
  service upstream's maintainers run; this fork keeps its builds off services
  it does not run (`ci/sundial.yml`, `enabled: false`).
  ([4fcfeca](https://github.com/coffeegrind123/camoucat-pro-free/commit/4fcfecac6cdd4f3f1bf453e4bd96e5e0a1a15218))
- **The build says its ARM64 emulation is fast.** It ships `capabilities.json`
  beside `properties.json` with `"armEmulation": "fast"`, so the launcher
  emulates a drawn ARM CPU (every Apple-GPU Mac) on this build and computes as
  the host on one where the emulation is still slow enough to time.
  ([1d9224c](https://github.com/coffeegrind123/camoucat-pro-free/commit/1d9224c086b25afae12a6a8ea3660c25cc57e7d4))

- **uBlock Origin's selected filter lists are the ten in its bundle.** Upstream
  bundles uBO and stops it updating lists, but uBO still selected regional lists
  for the browser's locale on first run and downloaded them before pages
  loaded. `fetch-ubo.py` turns off that regional selection in the bundled
  uBO. Ported from lang315.
  ([fetch-ubo.py](browser/scripts/fetch-ubo.py), [9ec4708](https://github.com/coffeegrind123/camoucat-pro-free/commit/9ec47080a87288f1227945ccc71170df07b3ce94), [2a48d607](https://github.com/coffeegrind123/camoucat-pro-free/commit/2a48d6072738d8ac47d428e34bbac130ae0735e2))
- **The release build checks uBO as a user that owns no file.** Every guard
  ran as the owner on the unpackaged build, so none saw a zip that hid uBO
  from another user. The build now unzips the release and installs the
  launcher as root, then runs the uBO guard as a user that owns neither. The
  guard names an unreadable addon, and fails when a page load still takes
  over 10 s once uBO is ready. Upstream merged the staging and packaging fix
  this guards, from [#1002](https://github.com/daijro/camoufox/pull/1002).
  ([a494551](https://github.com/coffeegrind123/camoucat-pro-free/commit/a494551287ec0585163f89607440fbb24aaa237d))
- **DuckDuckGo is the default search engine.** Upstream's #997 restored
  stock's engines and default. This fork keeps stock's engine list and makes
  DuckDuckGo the default, in the search service's own engine selection, where a
  page can't read it.
  ([search-default-duckduckgo.patch](browser/patches/search-default-duckduckgo.patch), [6e24feb](https://github.com/coffeegrind123/camoucat-pro-free/commit/6e24feb8b621bfdd794d1745105f08596a907040), [2a48d607](https://github.com/coffeegrind123/camoucat-pro-free/commit/2a48d6072738d8ac47d428e34bbac130ae0735e2))
- **Firefox 159.0.1**, where upstream pins 159.0. None of the files 159.0.1
  changes is touched by a patch. Offered as
  [#1004](https://github.com/daijro/camoufox/pull/1004) and closed: version
  bumps are the maintainers' call.
  ([267f73a](https://github.com/coffeegrind123/camoucat-pro-free/commit/267f73a6c41e76044ec607b1f0961ab98158d702))
- **Linux x86_64 releases built by this repo's CI**
  ([`build.yml`](.github/workflows/build.yml)), with sha256 digests. No PyPI or
  npm packages are published, and upstream's release train doesn't run. ([b70dc6c](https://github.com/coffeegrind123/camoucat-pro-free/commit/b70dc6c52c1605ad8bcf7c7770cf99d2235dd8a0))
  Upstream's tests of its `release.yml` (from
  [#1038](https://github.com/daijro/camoufox/pull/1038)) are dropped, since
  that file is not here. ([a0b9c5f7](https://github.com/coffeegrind123/camoucat-pro-free/commit/a0b9c5f7823fce58f8a2d4f6329de63431f4792b))
- **Releases name this repository under either of its names.** The
  repository was renamed from camoufox-free to camoucat-pro-free with
  upstream's Camoucat rename. The release source map stamps a pin from either
  name as `CamoucatProFree`, the source this fork's camoucore defaults to, and
  maps upstream's new daijro/camoucat to `Official` as well as the old name.
  ([446760e](https://github.com/coffeegrind123/camoucat-pro-free/commit/446760e75c514b9253e45e76806ad797cf2f6304),
  [0ad6947](https://github.com/coffeegrind123/camoucat-pro-free/commit/0ad6947b7b44cf1f9ff2ea27bd97cff5109e07b2),
  [c74eea1](https://github.com/coffeegrind123/camoucat-pro-free/commit/c74eea1d55700f60304d1911da835b5d009b8a69))
- **Releases are tag-driven and do not wait for Tests.** Pushing a matching
  `v<version>-<release>-cg.<n>` tag starts the release workflow; pushing to
  `main` does not create a release. The release workflow fails before building
  unless the tag names the pinned browser and its commit is on `main` with a
  successful `All tests passed` check.
- **No preflight of other targets.** Upstream's
  [#1055](https://github.com/daijro/camoufox/pull/1055) compiles the patched
  sources for five more targets (Windows, macOS, ARM64) on every pull request
  that changes the browser. This fork releases linux x86_64 only, so its pull
  requests build that one target, through the same `ci.run_build` command its
  release (`build.yml`) runs.
- **Link Preview stays on, as stock ships it.** Upstream's #966 turned
  `browser.ml.linkPreview.enabled` off. On stock 159.0 a long press on a link
  fetches the link target anonymously with `x-firefox-ai: 1`; with the feature
  off that request never happens, which the target's server can see. Page
  events are the same either way. ([e449d72](https://github.com/coffeegrind123/camoucat-pro-free/commit/e449d72970ee56e9a45474eb82520999c1a68505), guard
  [long-press-link-preview-parity.py](browser/tests/playwright/patches/long-press-link-preview-parity.py))
- **TLS and HTTP/2 parity guards.** `tls-client-hello-parity` and
  `http2-frames-parity` compare the ClientHello (JA3/JA4) and the HTTP/2 frames
  before the first request with stock Firefox of the built version. Ported from
  introvert's
  [5e51685](https://github.com/introvert/camoufox/commit/5e516857babd748209f472f0e5c43f75e38bb0c0)
  and kundisamurai's
  [7175d10](https://github.com/introvert/camoufox/commit/7175d10d16522a09028347d1feeb0fef955415c9).
  ([56c0126](https://github.com/coffeegrind123/camoucat-pro-free/commit/56c01268d1ca40962a1eed7a58e87061869bf5ba))
- **Stock-parity probe lab**
  ([`browser/tests/parity/`](browser/tests/parity)). It's a manual harness that
  diffs what a page sees in stock Firefox and in Camoufox, and it checks for
  leaks between contexts. ([9a9de49](https://github.com/coffeegrind123/camoucat-pro-free/commit/9a9de495c1d223b7225ec4ee6eb05b0081b6968b))
- **Incremental local builds.** Prepared trees keep their object directory, and
  changed additions are synced without rewriting unchanged files. `make
  build-js`, `make build-cpp`, and strict `make verify-patches` reduce rebuild
  time without changing the release build.
  ([8960323](https://github.com/coffeegrind123/camoucat-pro-free/commit/8960323299e7bb3905dad47f5c0353b156dd20af), [2dd90d6](https://github.com/coffeegrind123/camoucat-pro-free/commit/2dd90d65fe7546b3a10cb730cf8124f0d348e80d))
- **Read-only PropertyTracer audit.** [`audit-property-tracer.py`](browser/scripts/audit-property-tracer.py)
  checks the 77 native source sites behind page-observable properties after a
  Firefox upgrade. It does not inject runtime tracing or shipping code. See
  [Property tracer source audit](docs/property-tracer-audit.md).
  ([8473213](https://github.com/coffeegrind123/camoucat-pro-free/commit/84732136d0181a7796e6dfbbcec7c47f5427baf9))

## Maintenance

- [CI pipeline](ci/README.md) documents every merge-gating suite, shard and
  artifact.
- [Fork and closed-PR scanning](AGENTS.md#fork-and-upstream-review) defines how
  external Camoufox work is inventoried, measured and accepted or rejected, and
  how this fork's own merged upstream pull requests are checked for drift
  (`python3 -m ci.upstream_pr_drift`).
- [Patch upgrading](docs/patch-upgrading-guide.md) covers Firefox and Playwright
  syncs, patch regeneration and the required replay checks.
- [PropertyTracer audit](docs/property-tracer-audit.md) rechecks the native
  source sites behind page-observable properties after Firefox upgrades.

## Building locally

The browser builds on Linux. From the repository root:

```bash
cd browser
make bootstrap                 # host packages and mach bootstrap, once
make dir                       # fetch Firefox, sync additions, apply every patch
make verify-patches compare=true
make build
make package-linux arch=x86_64
```

After editing Juggler, prefs, or copied resources, use `make build-js`. After
editing C++, use `make build-cpp`. `make sync` only copies changed additions
and settings. `make dir` preserves `obj-*` by default; use
`CAMOUFOX_CLOBBER=1 make dir` for a clean rebuild. Every build links with
cross-language LTO and the PGO profile Mozilla trained for the same Firefox,
which `make dir` fetches ([`browser/scripts/pgo.py`](browser/scripts/pgo.py));
ccache does not cache the LTO link, so an incremental build still relinks
libxul. The optional Docker build can use sccache and persistent
compiler-cache volumes without changing release flags. Patch authoring and regeneration are covered in
[`docs/patch-upgrading-guide.md`](docs/patch-upgrading-guide.md).

## Installing

Each [release](https://github.com/coffeegrind123/camoucat-pro-free/releases) is one
Linux x86_64 browser zip. There is no separate checksum asset; GitHub exposes
the zip's SHA-256 in the release asset's `digest` field. Install the launcher
from the commit the release tag points at, so the two agree about config
properties. It is the `camoucat` wrapper in `packages/camoucat/pypi`, which brings
the coffeegrind123/camoucore commit it pins; PyPI's `camoucat`, `camoufox` and
`camoucore` are upstream's, and this fork publishes none of them:

```bash
pip install --force-reinstall "camoucat[geoip] @ git+https://github.com/coffeegrind123/camoucat-pro-free.git@<release commit>#subdirectory=packages/camoucat/pypi"
```

Up to `cg.22` the wrapper sits at the repository root: leave out the
`#subdirectory=`.

Code that imports `camoufox` needs the package under that name too, from the
same commit and after the wrapper, which satisfies its `camoucat==<version>`
pin (without the wrapper, pip stops rather than fetch upstream's):

```bash
pip install "camoufox @ git+https://github.com/coffeegrind123/camoucat-pro-free.git@<release commit>#subdirectory=packages/camoufox/pypi"
```

Up to `cg.22` there is no `camoufox` package: write that package from the release
commit's checkout with `python3 -m ci.release alias --name camoufox --out DIR`
and install `DIR` after the wrapper.

Releases up to `cg.21` predate the rename: their zip holds `camoufox-bin` and
their wrapper is `camoufox` (`"camoufox[geoip] @ git+..."`, imported as
`camoufox`). Releases up to `cg.19` predate the wrapper: install their launcher
with `#subdirectory=python` appended. Every commit reports the same package
version, hence `--force-reinstall`. There is no npm package: the npm wrapper in
`packages/camoucat/npm` is not served outside CI.
Unpack the zip, check its sha256 against the release's `digest`, and point the
launcher at it:

```python
from camoucat.sync_api import Camoucat

with Camoucat(executable_path="/opt/camoucat/camoucat-bin") as browser:
    page = browser.new_page()
    page.goto("https://example.com")
```

The launcher installs fpgen's model itself, pinned by URL and sha256. To
install it ahead of time, for example while building an image:

```bash
python -c "from camoucore.fpgen_model import ensure_fpgen_model; ensure_fpgen_model()"
```

`camoucat fetch` first consults a non-empty browser pin. This repository and
its source installs have an empty `browser-pin.json`, so bare `camoucat fetch`
falls back to the default source in the driver's
[`repos.yml`](https://github.com/coffeegrind123/camoucore/blob/main/python/camoucat/src/repos.yml),
which this fork's camoucore sets to `CamoucatProFree` (`CamoufoxFree` before
the rename, for wrappers up to `cg.22`). A stamped pin names its
fork tag. The source is also available explicitly:

```bash
camoucat fetch camoucatprofree/159.0.1-beta.35-cg.22   # camoufoxfree/ with cg.22's wrapper
```

The release zip can still be installed manually and passed through
`executable_path`, as shown above.

## Licensing

| Part | Licence |
|---|---|
| The browser (`browser/`) | [MPL-2.0](LICENSE) |
| Vendored Cursory trajectories | LGPLv3-or-later ([`NOTICE`](browser/additions/juggler/input/cursory/NOTICE)) |
| mousecrack's model and its port | MIT (`browser/additions/juggler/input/mousecrack/LICENSE`) |
| The `camoucat` release wrapper (`packages/camoucat/`) | MIT ([`LICENSE`](packages/camoucat/pypi/camoucat/LICENSE)) |
| The Python and TypeScript launchers | MIT, in [coffeegrind123/camoucore](https://github.com/coffeegrind123/camoucore) |
