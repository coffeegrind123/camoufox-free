# The test pipeline

Everything that runs a suite against Camoucat. The same definition runs on a
pull request, on a push to `main`, and for any caller of the `workflow_call` trigger that wants a
specific browser version, so there is one meaning of "the tests pass". Every job can be run locally
([Running a piece by hand](#running-a-piece-by-hand)).

```
resolve ── static ─────────────── lint, tribal rules, skiplist, self-tests  (seconds)
             └─ build or fetch ─┬─ patch guards × 3 + skiplist audit
                                ├─ build-tester ─────── 8 fingerprint profiles
                                └─ once guards and build-tester pass:
                                     ├─ playwright × 6 shards   (upstream suite + our own)
                                     ├─ native ───────── leaks, contexts, crash recovery
                                     ├─ sundial ──────── stealth grade
                                     └─ growth × 7 shards  memory growth, one test per runner
                             │
                          summary ──► one comment on the PR ──► gate: "All tests passed"
```

A push to `main` whose tree a passing pull request run already tested (nothing
else merged in between) runs none of that again. `resolve` finds the run
(`ci.carry`), `carry-browser` takes over the browser it tested, `sundial` runs
against it, since a pull request from a fork has no credential for it, and
`summary` reports the carried results with this run's grade, the newest of each
from every attempt of the run (`ci.carry --results`). Each pull request
run records the tree it tested as a `tested-tree-<tree>` artifact. A push that
lands any other tree, or whose run's browser has expired (three days), is tested
in full.

## Jobs

| Job | Runner | What it proves |
|---|---|---|
| `static` | `ci.run_native --subset rules`, `pytest ci/tests`, `browser/scripts/check-input-dispatch.py` | Settled decisions still hold, the skiplist is valid, input goes through one chokepoint, the pipeline reports honestly |
| `build` / `fetch-browser` | `ci.run_prepare`, `ci.run_build` | The browser under test: built and packaged from this branch by the command a release's build runs, or the published release built from the same sources |
| `preflight` | `ci.run_prepare`, `ci.run_build --preflight` | Each target only a release builds (linux arm64, windows x86_64 and i686, macos x86_64 and arm64) configures, passes the export tiers, and compiles every source file a patch or an addition touches ([below](#what-a-release-builds)) |
| `patch-guards` | `ci.run_patch_guards --group spoofing\|automation\|parity`, `ci.run_skiplist_audit` | One guard per shipped behaviour ([`browser/tests/playwright/`](../browser/tests/playwright/README.md)); every skiplist entry still fails |
| `build-tester` | `ci.run_build_tester` | The raw binary against the anti-detect checks ([README](../browser/tests/build-tester/README.md)) |
| `playwright` | `ci.run_playwright --shard i/6` | Upstream playwright-python's suite, plus [`browser/tests/playwright/camoufox/`](../browser/tests/playwright/camoufox/README.md) |
| `native` | `ci.run_native --subset browser` | Leaks, context isolation, crash recovery ([below](#camoucats-own-suite)) |
| `growth` | `ci.run_native --subset growth --shard i/2` | Memory growth, in two shards |
| `carry-browser` | | A carried push to `main`: the pull request run's browser, cached for `main` when it was built |
| `sundial` | `ci.run_sundial` | The stealth grade ([below](#stealth-grade)) |
| `summary` | `ci.summarize` | Folds every result into one table and a pull request comment |
| `gate` | | The required check, **`All tests passed`** |

## The driver

This repository builds the browser. The drivers that launch it, the Python and
TypeScript launchers, ship in the one `camoucore` package as
`camoucore.camoucat` (npm: `camoucore/camoucat`). Upstream develops and
publishes it in [CamouBrowser/camoucore](https://github.com/CamouBrowser/camoucore);
this fork's driver is
[coffeegrind123/camoucore](https://github.com/coffeegrind123/camoucore),
upstream's with this fork's launcher changes and without telemetry, which
publishes no PyPI or npm packages. Driver and launcher changes
(Python and TypeScript, fingerprints, the CLI) go to
coffeegrind123/camoucore:
the static job's `python3 -m ci.check_no_driver` fails a pull request that adds
`python/`, `typescript/`, any `camoucat/` module but its `__init__.py` (camoucore's
`wrapper-init.py`, byte for byte) and `__main__.py`, or Python or TypeScript
outside `browser/`, `ci/`, `.github/` and `packages/camoufox/`. It also fails a test that imports
`camoucat.<module>` for a module camoucore.camoucat does not have: core modules such as `virtdisplay`, `fpgen_model` and `_warnings` are
`camoucore.<module>`.

What this repository still carries is the `camoucat` package, a **release
wrapper** with no launcher code of its own, laid out as camoucore's
[RELEASING.md](https://github.com/coffeegrind123/camoucore/blob/main/RELEASING.md)
("The wrapper packages") says. Upstream publishes it to PyPI and npm; this fork
publishes it nowhere, and the Python wrapper is installed from git. It lives in
[`packages/camoucat/`](../packages/camoucat):

| File | What it is |
|---|---|
| [`pypi/pyproject.toml`](../packages/camoucat/pypi/pyproject.toml) | The Python `camoucat`: depends on `camoucore @ git+https://github.com/coffeegrind123/camoucore@<commit>#subdirectory=python` (and `camoucore[geoip] @` the same for the `geoip` extra), never a registry version, since PyPI's camoucore is upstream's; the `camoucat` console script is `camoucore.camoucat.__main__:cli` |
| [`pypi/camoucat/`](../packages/camoucat/pypi/camoucat) | `import camoucat` re-exports `camoucore.camoucat`, and `__init__.py` (camoucore's `browser-ci/src/camou_browser_ci/wrapper-init.py`, byte for byte) makes every `camoucat.<m>` the same module as `camoucore.camoucat.<m>`, so a new camoucore module needs nothing here; `__main__.py` makes `python -m camoucat` the CLI |
| [`npm/`](../packages/camoucat/npm) | The npm `camoucat` (packed from `npm/`, so its LICENSE is the wrapper's): depends on `camoucore` `X.Y.Z` with a `playwright-core` peer; `index.js` re-exports `camoucore/camoucat` and the `camoucat` bin imports `camoucore/camoucat/cli.js`. npm cannot install from a git subdirectory, so that pin stays a version: CI installs the pinned commit's camoucore into the npm directory first, which satisfies it. Outside CI it would resolve upstream's npm camoucore, so this fork does not serve the npm wrapper |
| [`pypi/camoucat_pin/browser-pin.json`](../packages/camoucat/pypi/camoucat_pin/browser-pin.json) and `npm/camoucat_pin/browser-pin.json` | The browser release this wrapper was tested with, byte-identical copies. `{}` in the checkout; `ci.release stamp` writes both. The launcher reads it before its own as `importlib.resources.files("camoucat_pin") / "browser-pin.json"` (Python) or `camoucat/camoucat_pin/browser-pin.json` (npm) |
| [`pypi/README.md`](../packages/camoucat/pypi/README.md) | A link to the repository's README; `ci.release stamp` replaces it with a copy |
| `pypi/camoucat/LICENSE`, `npm/LICENSE` | MIT, the wrapper's licence (camoucore's too). The browser sources stay under the root [LICENSE](../LICENSE) (MPL-2.0), which neither package ships |

Both pyproject.toml pins must name one full coffeegrind123/camoucore commit,
`ci/driver-ref` must name the same commit, the npm pin must be an exact version
with its `playwright-core` peer, and the two pin copies must agree;
`python3 -m ci.release driver` prints the commit and fails otherwise.
`ci/check_wrapper.py` checks an installed wrapper against the contract (every
module aliased, the pin read is the wrapper's, both commands run, and the
installed camoucore is the commit the wrapper pins); `.github/actions/driver`
runs it, on `camoucat` and on the package under its old name, `camoufox`
([its own package](#the-camoufox-packages); this fork publishes neither). Raising the
driver is a pull request here that moves `ci/driver-ref` and both
pyproject.toml pins to a newer coffeegrind123/camoucore `main` commit.

Every job that drives the browser installs the driver the same way, through
[`.github/actions/driver`](../.github/actions/driver/action.yml):

| `ci/driver-ref` | What the jobs install |
|---|---|
| missing or empty | The wrapper from this checkout, `pip install "./packages/camoucat/pypi[<extras>]"`, which resolves the camoucore it pins; where a job asks for npm, `packages/camoucat/npm` packed and installed with its pinned camoucore (upstream's, from npm) |
| a camoucore branch, tag or commit (this fork: always the pinned commit) | That commit of coffeegrind123/camoucore, checked out into `.ci-work/camoucore` and installed by its `scripts/install-driver.sh <wrapper> <venv> <npm-dir>` (`camoucat`, or `camoufox` for the static job's second install), then this checkout's wrapper on top without dependencies (`pip install --no-deps`, and `packages/camoucat/npm` packed and installed), so `camoucat` is that commit's launcher with this repository's pin. `check_wrapper.py --camoucore-commit` fails unless it is the commit the wrapper pins |

The file holds one ref; lines starting with `#` are ignored. Upstream sets it
only on a branch that needs unreleased driver code. This fork sets it
permanently, to the commit the wrapper pins, because coffeegrind123/camoucore
has no published release for the default path to install.

The generators that write driver data (`browser/scripts/gen-fonts-json.py`,
`gen-font-groups.py`) write into a camoucore checkout: `--camoucore <dir>`,
`CAMOUCORE_DIR`, or a `camoucore` directory next to this checkout. Their output
lands through a camoucore pull request. The drift checks here
(`verify-fonts.py`, `ci/tests/test_essential_aliases.py`,
`test_cpu_estimates.py`) compare the browser with the installed driver.

**The browser ships first, then the driver.** A driver checks the interface a
browser declares ([`browser/INTERFACE`](../browser/INTERFACE), copied into each
release's `manifest.json`) and launches only builds inside its own
`MIN_INTERFACE`..`INTERFACE` range. A change to what the browser reads or
accepts from a launcher bumps `browser/INTERFACE` here and raises the driver's
`INTERFACE` in camoucore, as a pair of pull requests. A change that neither
side reads (a patch fix, a new spoofed value inside an existing key) keeps the
interface and needs no driver change.

1. Bump `browser/INTERFACE` here, with the browser change, in a pull request
   whose `ci/driver-ref` and pyproject.toml pins name the coffeegrind123/camoucore
   commit that speaks the new interface. CI tests the browser against that
   driver.
2. Release the browser (a `-cg.N` tag, [Releases](#releases)). Drivers already
   installed keep launching the builds they already accept.
3. Merge the driver change to coffeegrind123/camoucore `main`, raising its
   `INTERFACE`, and pin that `main` commit here.

### A paired change

A change that needs both the browser and the driver is one pull request here
and one in camoucore. Each names the other and is tested on the other's head:
`ci/driver-ref` here names the camoucore branch, and camoucore's
`python/camoucat/browser-ref` names this pull request (`pull/<number>`), which
makes camoucore's CI run the `camoufox-dist` build this pull request's `build`
job uploaded. That build is kept for three days; camoucore's CI uses it only
from a branch of this repository or of a fork its
[`.github/browser-fork-owners`](https://github.com/coffeegrind123/camoucore/blob/main/.github/browser-fork-owners)
lists.

They land in this order, written once in camoucore's
[RELEASING.md](https://github.com/coffeegrind123/camoucore/blob/main/RELEASING.md#a-paired-change).
From a camoucore checkout, `scripts/pair.py <this pull request> <the camoucore
one>` checks the pair and prints the next step; it never merges or pushes
here.

1. Open both, each naming the other, and work until both are green on each
   other's head.
2. Write the camoucore pull request's head commit to `ci/driver-ref`, so `main`
   never names a branch. The camoucore branch is not force-pushed after this.
3. Merge the pull request here.
4. Release the browser (`release.yml`): with `ci/driver-ref` set, the browser
   alone. Published drivers keep launching the builds they already accept.
5. In camoucore, delete `browser-ref`, so its pull request is tested on that
   release, and merge it.
6. Release camoucore.
7. Here, in one pull request, empty `ci/driver-ref` and pin the wrapper to that
   camoucore (`pyproject.toml` and `package.json` in `packages/camoucat/`). The next release
   publishes the wrapper.

## Which browser, which suite

`ci/versions.py` answers both, and every entry point uses it:

| Question | Answer |
|---|---|
| Browser | `browser/upstream.sh`, or the version a caller passes |
| Suite | The newest released playwright-python tag whose pinned Firefox is not ahead of that browser, and which is below the Playwright ceiling the installed driver declares (its `playwright<X` requirement) |

Playwright trails Firefox and skips versions, so the suite's Firefox is often a
release or two behind the browser. That is the normal case; the summary says
which rule picked the tag. The ceiling exists because `camoucat.server` imports
a private Playwright API and every Playwright minor may change Juggler.

```bash
python3 -m ci.versions --json
python3 -m ci.versions --browser-version 153.0.4 --json
```

Only suite selection follows `--browser-version`; the build always reads
`upstream.sh`. `--check-upstream`, which the workflow passes, refuses a version
the branch does not pin, so an old browser is never judged against a new suite.
An upgrade to a new Firefox is therefore a branch that edits `upstream.sh`.

## The Playwright suite

Upstream playwright-python at the resolved tag, fetched fresh every run and run
unmodified. `ci/pw_camoufox_plugin.py` adapts the environment around it, and
`ci/suite.py` overlays [`browser/tests/playwright/camoufox/`](../browser/tests/playwright/camoufox/README.md).
Why there is no vendored copy: [`browser/tests/playwright/README.md`](../browser/tests/playwright/README.md#why-there-is-no-vendored-suite).

`ci/run_playwright.py` names its targets explicitly, so nothing is left out
silently:

| Targets | How they run |
|---|---|
| `tests/async/`, `tests/sync/` | One pytest process |
| `tests/common/`, `tests/test_reference_count_async.py` | Their own process: they start their own event loop |
| `tests/test_installation.py` | Excluded, with a reason |

`unclaimed()` fails the run if upstream adds a test path that is neither in
`TARGETS` nor in `EXCLUDED`.

### Isolated world first

Camoucat ships with Playwright's code in an isolated world, but upstream's tests
assume the main world (they read globals their own page scripts defined). Each
group therefore runs in up to three passes:

| Pass | `CI_WORLD` | What it establishes |
|---|---|---|
| 1 | `isolated` | The browser as users run it |
| 2 | `main` | The pass-1 failures again, isolation off |
| 3 | `main` | What failed in both, once more; normally empty |

A test that passes only in pass 2 is a **main-world fallback**: it counts as a
pass, and the summary reports `main_world_fallback_count`. That number is the
isolated-world conformance gap; a jump means the isolation boundary moved. Both
rerun passes run only when the failure set is non-empty, because pytest's
`--last-failed` with nothing to filter reruns the whole group.

Pass 1 is cost-bounded: a 90 s per-test timeout, and upstream's own reruns off
(`CI=""`, because upstream's conftest overrides `--reruns`).

Some modules **hang** rather than fail under isolation. A Playwright feature
that works by replacing a page global, such as `route_web_socket` (which
replaces `window.WebSocket`) or a binding the page calls, lands in the isolated
world, so anything the page itself does never reaches it. In the sync API no
timeout can stop such a hang cleanly. Those modules are listed in
`ISOLATION_HANGS` in `ci/run_playwright.py` and run directly in the main world,
counted as fallbacks. The `route_web_socket` gap is real for users too:
[#775](https://github.com/daijro/camoufox/issues/775).

### The skiplist

[`ci/skiplist.yml`](skiplist.yml) deselects the upstream tests Camoucat fails on
purpose, each with a reason (`ci/summarize.py` rejects an entry without one).
A reason is not evidence, so `ci/run_skiplist_audit.py` runs every entry in the
main world with the skiplist off and **fails the build if a skipped test
passes**. An entry whose test passes or fails with machine speed names, in
`checked_by`, the patch guard that checks its reason instead.
`ISOLATION_HANGS` is a different list: those tests pass in the main
world, so they would fail the audit, and `test_isolation_hangs_are_not_in_the_skiplist`
keeps the two apart.

The entries cover keyboard input Camoucat presses as a real keyboard would,
client certificates the browser must present during the TLS handshake,
HTTPS-First through upstream's GET-only test proxy, the popup blocker Camoucat
keeps on, and scrollbars Camoucat does not hide in headless mode. CI is the
authority on what fails; a local run is a hypothesis.

## Camoucat's own suite

`browser/tests/native/` covers what the Playwright suite cannot ask about:

| Area | What it checks |
|---|---|
| Leaks | Launching and killing browsers leaves no file descriptors, sockets, child processes or X11 lock files, and the cost does not grow with launch count |
| Contexts versus browsers | Two contexts in one browser get different fingerprints; two pages in one context get the same one |
| Crashes | Killing the browser, the X server, a content process or the driver mid-run leaves nothing behind, and the next launch works (`test_crash_recovery.py`) |
| Memory growth | One mechanism (iframes, canvas readback, WebGL contexts, workers, script compilation, font measurement) driven N and 4N times, under each identity OS, retains a bounded amount once collected (`test_memory_growth.py`, the `growth` job) |
| Settled decisions | Every mechanically checkable rule in [`ci/tribal-rules.yml`](tribal-rules.yml) (`test_tribal_rules.py`) |
| GPU display | `headless="virtual-gpu"` renders on the card `CAMOUFOX_GPU` names, the identity claims that card, and the Xorg server exits with the browser (`test_gpu_display.py`). No runner has a GPU, so the `gpu` subset is run by hand and is not part of `all` |

## Stealth grade

`ci/run_sundial.py` reports **a letter grade and a count**, nothing else: no
vector name, value or source, and no per-category breakdown. Everything that
leaves `redact()` is checked against a whitelist (`_PUBLISHABLE`), so adding a
field fails the run. The request asks for the score only (`?auto=1&score=1`),
and a full report arriving anyway fails the run.

```json
{ "grade": "A", "checks_total": 412, "checks_passed": 403, "pass_rate": 0.978,
  "out_of_scope_failed": 6, "cross_os_total": 24, "cross_os_passed": 5,
  "os": "linux", "sundial_version": "0.3.1", "schema_version": 1 }
```

| Setting | Where |
|---|---|
| On/off switch, gated categories, `min_pass_rate` | [`ci/sundial.yml`](sundial.yml) |
| Credential | `SUNDIAL_AUTOMATION_KEY` secret; `SUNDIAL_USERNAME` is optional |
| Keep an encrypted full report for yourself | `SUNDIAL_REPORT_AGE_RECIPIENT` (an `age` public key) |

Cross-OS checks read the host rather than the disguise, so they are counted
separately and never scored. Without a credential (a fork pull request) the job
is skipped and the summary says so.

To see which category fails, run locally; `--explain` is refused under GitHub
Actions:

```bash
python3 -m ci.run_sundial --explain --binary /path/to/camoucat-bin
```

## The aggregate gate

The `gate` job reports one check, **`All tests passed`**, so the check list does
not change when a suite is added or resharded. Anything that is not `success`
fails it, including `skipped`, except:

| May be skipped | When |
|---|---|
| `build`, `preflight` | The browser was fetched, not compiled |
| `fetch-browser` | The browser was compiled, not fetched |
| `sundial` | Disabled in `ci/sundial.yml`, or no credential |
| `carry-browser` | The push to `main` was not carried |
| every suite but `sundial` | The push to `main` was carried; `summary` requires their results from the pull request run |

`sundial` may also record a `skip` result when the sundial service is
unreachable. A rejected credential, a full report, or a score under the floor
still fails.

Branch protection requires this check. The settings are in
[`ci/branch-protection.json`](branch-protection.json). To reapply them (needs
admin):

```bash
gh api -X PUT repos/<owner>/<repo>/branches/main/protection --input ci/branch-protection.json
```

| Setting | Why |
|---|---|
| `enforce_admins: false` | A maintainer can still merge when CI itself is broken |
| `strict: false` | A pull request need not be rebased onto `main` before merging; otherwise every push to `main` would force a rebuild of every open pull request |
| No required reviews | A solo maintainer cannot approve their own pull request |

## Cost control

Each tier gates the next, so a lint failure never reaches the build:

| Tier | Jobs | Time |
|---|---|---|
| 0 static | lint, self-tests, settled decisions | seconds |
| 1 browser | build and five preflights (browser sources changed) or fetch (they did not) | minutes to hours |
| 2a smoke | patch guards, skiplist audit, build-tester | about 15 min |
| 2b full | Playwright × 6, native, growth × 7, stealth | about 40 min |
| 3 gate | the required check | seconds |

| Mechanism | Effect |
|---|---|
| **Fetch instead of build** | A pull request that does not touch browser sources tests the published release built from exactly this tree's sources (`ci.release paired`). With no such release, it builds. |
| **Compiled-input cache** | The build cache is keyed on a hash of the compiled inputs only (`ci/browser_inputs.py`). On a hit the browser is restored and this branch's Juggler JavaScript and other resources, the files Juggler's `moz.build` lists in `FINAL_TARGET_FILES`, are laid over it. Everything else, including any new file type, counts as native and forces a build. |
| **No partial restore** | That cache has no `restore-keys`: a partial match would hand the tests a browser built from different sources. A self-test checks the key covers every browser-affecting path. |
| **Warm ccache** | Pushes to `main` that build, and a twice-weekly schedule, keep the ccache from being evicted; pull requests restore it. A carried push builds nothing, so it caches the pull request's browser under the compiled-input key instead. |
| **Carried pushes** | A push to `main` that lands the tree its pull request run tested reuses that run's results ([above](#the-test-pipeline)). |
| **PGO and LTO** | Every build uses Mozilla's PGO profile for the same Firefox and links libxul with cross-language LTO, as a release does ([`builds-are-optimized-like-stock`](tribal-rules.yml)). ccache caches the compiles, not that link, so a warm build still pays for it. |
| **Network retries only** | `ci.run_prepare` (`setup-minimal`, `dir`, `mozbootstrap`) retries only failures that read as transient network errors. A failed hunk or compile error fails at once. |

Pushing to a branch cancels its running build (`cancel-in-progress`). A tag
build first verifies that the tag names the current `upstream.sh` browser, that
the tagged commit is on `main`, and that `All tests passed` succeeded on exactly
that commit. A failed or missing gate stops the release before compilation.

## What a release builds

A release builds six targets and a pull request builds one. Every step of a
release's build therefore also runs on a pull request
([`one-build-entry-point`](tribal-rules.yml)):

| | Pull request | Release |
|---|---|---|
| Runner setup | [`build-host`](../.github/actions/build-host/action.yml) | the same action |
| Source tree | `ci.run_prepare` | the same |
| linux x86_64 | `ci.run_build`: `multibuild.py` retargets, builds and packages | the same command |
| The other five targets | `ci.run_build --preflight`: `multibuild.py` retargets, then [`preflight.py`](../browser/scripts/preflight.py) configures, runs the `pre-export`, `export` and `pre-compile` tiers and compiles the objects of every patched or added source file | `ci.run_build`: the full build |

A preflight does not link or package, so a link error on a cross-compiled
target is still found by a release. Its compiles are cached per target, and a
target that passed is not preflighted again until the browser's compiled
inputs, `build-host` or the runner scripts change; the twice-weekly scheduled
run preflights every target regardless.

## Releases

This fork releases from [`build.yml`](../.github/workflows/build.yml) and
publishes nothing to PyPI or npm. Pushing a tag
`v<version>-<release>-cg.<n>` (`v156.0.1-beta.32-cg.8`), where `<version>` and
`<release>` are `browser/upstream.sh`'s, builds the Linux x86_64 browser with
LTO and PGO and publishes its zip as a GitHub prerelease. Once the zip's digest,
launch and the Docker image are checked, the release is marked stable and
Latest by hand, and older releases are deleted. The build refuses a
tag that names another browser, and `make dir` refuses to build without the
PGO profile Mozilla trained for this Firefox, pinned in
`browser/scripts/data/pgo-profiles.json` (see `browser/scripts/pgo.py`). Tags
`font-bundle-*` start no build.

These releases carry no `manifest.json` and their tags are not upstream's
`v<version>-<release>`, so `ci.release paired` finds none: a pull request that
leaves the browser alone still builds it rather than fetching a release.
The build reads the committed uBlock Origin pin (`browser/scripts/data/ubo.json`)
once, passes it to packaging, and names the bundled version in the release
notes. Packaging fails if the zip has an entry other users can't read, and the release build then
unzips the package as root and runs `ubo-lists-frozen.py` and
`ubo-seeded-start.py` as a user that owns neither the browser nor the launcher,
as the Docker image runs it. Before that, the release's own browser generates
uBO's selfie (`fetch-ubo.py seed`) and `fetch-ubo.py inject` adds it to the zip,
so a fresh profile's uBO starts warm. The test pipeline resolves its own pin once
per run, stages it into both built and restored browsers and seeds each
(`browser/scripts/seed-ubo.sh`).

### The camoufox packages

Camoucat was called Camoufox. [`packages/camoufox/`](../packages/camoufox) holds the PyPI and npm
packages under that name. They carry no launcher and no pins: each depends on
`camoucat` at exactly this wrapper's version (`packages/camoucat/pypi/pyproject.toml`), a version the
registries do not carry, so only this fork's wrapper satisfies it and a missing
wrapper stops pip instead of fetching upstream's `camoucat`. Importing or
running them is this fork's camoucore's `camoucore.camoufox`, which does not
warn. `ci/tests/test_release.py` keeps the versions equal; raise them together
with the wrapper's. This fork publishes neither: install the wrapper, then the
package, from the same commit (`#subdirectory=packages/camoucat/pypi`, then
`#subdirectory=packages/camoufox/pypi`).

The static job of every pull request installs both on the checkout's `camoucat`
and runs `ci/check_wrapper.py --launcher camoufox` on them.

### Real pages

[`real-pages.yml`](../.github/workflows/real-pages.yml) runs
`ci/run_real_pages.py` daily against the newest browser prerelease. It loads a
few real pages (an hCaptcha challenge, the Wikipedia portal) under each identity
OS. For each page it records the tab's peak RSS and the most times one file is
mapped into it. A file mapped hundreds of times is the shape of #1198, where
the tab made one font per named instance of one file; a healthy tab maps files
a few dozen times at most. A page over either limit opens an issue, one per
release. The run needs the network, so it gates nothing. A maintainer labels a
real regression `regression`, which holds the train. Dispatch it with `tag` to
check another release.

## Running a piece by hand

| Command | Needs a browser | What it runs |
|---|---|---|
| `python3 -m ci.run_prepare` | | `make setup-minimal`, `dir`, `mozbootstrap` |
| `python3 -m ci.run_build` | | The browser build and package for linux x86_64; `--target`, `--arch` for another |
| `python3 -m ci.run_build --target windows --arch x86_64 --preflight` | | Preflight one target |
| `python3 -m ci.run_patch_guards --binary <bin>` | yes | Patch guards; `--group spoofing\|automation\|parity`, `--only <name>` |
| `env -u DISPLAY -u WAYLAND_DISPLAY python3 -m ci.run_patch_guards --binary <bin> --only webgl-headless-parity` | yes | Native-headless WebGL renders and reports the pinned GPU without X11 ([design note](../docs/headless-webgl.md)) |
| `python3 -m ci.run_patch_guards --binary <bin> --only stock-gpu-parity` | yes | WebGL and WebGPU against stock Firefox of the same version, downloaded into `.ci-work` ([upgrade step](../docs/patch-upgrading-guide.md#browser-owned-gpu-values)) |
| `python3 -m ci.run_build_tester --binary <bin>` | yes | build-tester |
| `python3 -m ci.run_skiplist_audit --binary <bin>` | yes | Every skiplist entry still fails |
| `python3 -m ci.run_playwright --binary <bin>` | yes | The Playwright suite; `--shard 3/6` for one shard |
| `python3 -m ci.run_native --subset rules` | | Settled decisions |
| `python3 -m ci.run_native --subset browser --binary <bin>` | yes | Leaks, contexts, crashes |
| `python3 -m ci.run_native --subset growth --binary <bin>` | yes | Memory growth; `--shard 1/2` for half |
| `CAMOUFOX_GPU=<pci> python3 -m ci.run_native --subset gpu --binary <bin>` | yes | `headless="virtual-gpu"` on a real GPU |
| `python3 -m ci.run_sundial --binary <bin>` | yes | The stealth grade (needs the credential) |
| `python3 -m ci.run_real_pages --binary <bin>` | yes | [Real pages](#real-pages) under each identity OS (network, Linux) |
| `python3 -m ci.summarize --results-dir .ci-work/results` | | The summary table |
| `GITHUB_EVENT_NAME=schedule python3 -m ci.release target` | | What the train would promote |
| `python3 -m ci.release browser-plan` | | Whether a browser would be built or reused |
| `python3 -m ci.release paired` | | The release built from this tree |
| `python3 -m ci.release driver` | | The coffeegrind123/camoucore commit the wrapper pins, and that `ci/driver-ref` names it |
| `<venv>/bin/python ci/check_wrapper.py [--launcher camoufox] [--npm-dir DIR]` | | An installed wrapper is camoucore's launcher (run outside the checkout); `--launcher camoufox` for the wrapper under its old name |
| `python3 -m ci.check_no_driver` | | No launcher code in this repository, and no import of an unaliased `camoucat.<module>` |
| `python3 -m ci.check_driver_ref --on-main` | | `ci/driver-ref` is empty or a full camoucore commit, as `main` requires |
| `python3 browser/scripts/fetch-ubo.py resolve` | | The uBlock Origin release a cut would bundle |
| `make -C browser stage-ubo` | | Bundle it into your build tree's `dist/bin`, as packaging does |
| `python3 -m pytest ci/tests -q` | | The pipeline's own tests |

`<bin>` is a `camoucat-bin`; `make -C browser path` prints the one in your
build tree. Each runner writes one result file to `.ci-work/results/`
(`run_prepare` writes none). A required suite with no result file is a
**failure**, never a skip.

The runners, and `ci/tests`, import the `camoucat` driver: install it first,
through the wrapper (`pip install "./packages/camoucat/pypi[geoip]"`) or from a camoucore
checkout (`scripts/install-driver.sh camoucat <venv> -`).

## Self-tests

`ci/tests/` asserts the pipeline reports honestly: redaction leaks nothing,
skips carry reasons, shards partition exactly once, and version resolution never
picks a suite newer than the browser. They run in the `static` job.
