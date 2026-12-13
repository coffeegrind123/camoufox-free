#!/usr/bin/env python3
"""Release planning and verification helpers.

This fork publishes a browser by tag through .github/workflows/build.yml. Before
compiling, `check-release` requires the tag to name the browser in upstream.sh,
the tagged commit to be on main, and the test pipeline's `All tests passed`
gate to have succeeded on exactly that commit. A browser release's number is not
committed: its tag supplies it, and `set-build` writes it into a working tree
when reproducing a build. The train and promotion helpers below remain
upstream-compatible tooling; this fork does not run the upstream release train
and publishes no packages to PyPI or npm.

The "library" here is the `camoucat` release wrapper (pyproject.toml,
camoucat/ and camoucat_pin/ at the repository root for PyPI; npm/ for npm): the
camoucore.camoucat launcher from the one `camoucore` package under its own
name, plus camoucat_pin/browser-pin.json. This fork's wrapper pins
https://github.com/coffeegrind123/camoucore by git URL at one commit, the commit
ci/driver-ref names (`driver` checks both). Each wrapper release is
paired with exactly one browser release -- the one built from the same sources,
found by `ci.browser_inputs.source_digest()` in the release's manifest.json
asset -- and `stamp` writes that pairing into camoucat_pin/browser-pin.json and
its npm copy, which the launcher reads (Python:
importlib.resources.files("camoucat_pin"); npm:
camoucat/camoucat_pin/browser-pin.json). A library therefore never runs a
browser it was not released with unless its user explicitly chooses another.

The same wrapper is published again as `camoufox`, the name before Camoucat:
`alias --name camoufox` writes it from the stamped checkout, renaming the
package and adding a dependency on `camoucat` at the same version, so the two
never drift. camoucore.camoufox warns that the name is now camoucat (this
fork's camoucore keeps it silent). It is
built, checked and published after `camoucat`, in jobs of its own, and shares
its version counter.

The wrapper is only published against a released camoucore: lib-plan refuses
while ci/driver-ref names an unreleased camoucore ref, or while the pinned
camoucore version is missing from PyPI or npm. In this fork ci/driver-ref is
always set, so lib-plan never publishes, and nothing this fork's CI runs calls
it or the registry lookups.

A browser release's number is not committed anywhere: its tag points at the
tested main commit, and `set-build` writes the number from the tag name into the
build's working tree. Rebuilding from the tag with `set-build` reproduces it.

    python3 -m ci.release target                 # the commit (and stable tag) this run releases
    python3 -m ci.release browser-plan           # build a new browser, or reuse one
    python3 -m ci.release set-build --tag TAG     # upstream.sh names TAG's number (working tree only)
    python3 -m ci.release manifest --tag T --digest D --commit C [--ubo PIN]   # the release's manifest.json
    python3 -m ci.release paired [--root DIR] [--releases JSON]  # the browser release for this tree
    python3 -m ci.release lib-plan --channel prerelease|stable [--tag vX.Y.Z]
    python3 -m ci.release stamp --browser-tag T --py-version V --npm-version V   # the checkout, for a release
    python3 -m ci.release stamp --browser-tag T   # the installed driver's pin, for a CI fetch
    python3 -m ci.release driver                  # the camoucore commit the wrapper pins
    python3 -m ci.release alias --name camoufox --out DIR   # the wrapper under its old name
    python3 -m ci.release lib-diff --channel C --wheel W --tarball T --py-version V --npm-version V [--package camoufox]
    python3 -m ci.release promote                 # paired browser -> stable, latest
    python3 -m ci.release check-promotable --tag vX.Y.Z
    python3 -m ci.release check-release --tag vX.Y.Z-prefix.N[-cg.N]
    python3 -m ci.release tested                  # passed=true when the gate passed on HEAD
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

from ._util import BROWSER_ROOT, REPO_ROOT, die, gh_headers, http_json, log, read_upstream_sh, run, set_output
from .browser_inputs import BROWSER_DIRS, BROWSER_FILES, NON_NATIVE_SCRIPTS, source_digest

PYPI_PROJECT = "camoucat"
NPM_PACKAGE = "camoucat"
# The checked-in wrapper is also published under these old names (`alias`),
# with the same version; the version counter counts all of them.
ALIASES = ("camoufox",)
# The one camoucore package the wrapper depends on, at one exact version; the
# launcher in it is camoucore.camoucat (npm: camoucore/camoucat).
DRIVER_PACKAGE = "camoucore"
PIN_PACKAGE = "camoucat_pin"
PIN_FILE = REPO_ROOT / PIN_PACKAGE / "browser-pin.json"
PYPROJECT = REPO_ROOT / "pyproject.toml"
# The npm wrapper is packed from npm/, so its tarball carries npm/LICENSE (MIT)
# rather than the repository's LICENSE, which npm adds from a package's root.
NPM_DIR = "npm"
PACKAGE_JSON = REPO_ROOT / NPM_DIR / "package.json"
# The browser pin, once per package; stamp writes both, and they must agree.
PIN_PATHS = (f"{PIN_PACKAGE}/browser-pin.json", f"{NPM_DIR}/{PIN_PACKAGE}/browser-pin.json")
# A camoucore git ref CI installs the driver from instead of the pinned release.
DRIVER_REF = REPO_ROOT / "ci" / "driver-ref"

# Attached to every browser release; how a library finds its browser.
MANIFEST_ASSET = "manifest.json"

# The one check the test pipeline reports. Run by release.yml it is named
# "tests / All tests passed"; run on a pull request, "All tests passed".
GATE_CHECK = "All tests passed"

# An open issue with this label holds the train's promotion.
REGRESSION_LABEL = "regression"

# The source name each release repository has in the launcher's repos.yml
# (camoucore's camoufox/repos.yml; this fork's camoucore names CamoufoxFree).
BROWSER_SOURCE_NAMES = {
    "daijro/camoufox": "Official",
    "camoufox/camoufox": "Official",
    "coffeegrind123/camoufox-free": "CamoufoxFree",
    "coryking/camoufox": "CoryKing",
    "jwriter20/camoufox": "JWriter20",
}

STABLE_TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
# Every published library version is tagged: vX.Y.Z, or vX.Y.ZbN for a
# prerelease (PEP 440 spelling, so it never reads as a browser tag).
LIBRARY_TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)(?:b(\d+))?$")
# What a library (wrapper) release ships besides the browser it pairs with.
LIBRARY_FILES = ("pyproject.toml",)
LIBRARY_DIRS = (PYPI_PROJECT, PIN_PACKAGE, NPM_DIR)
_BROWSER_TAG = re.compile(
    r"^v(?P<version>[^-]+)-(?P<prefix>[a-z]+)\.(?P<n>\d+)(?:-cg\.(?P<cg>\d+))?$"
)


# ---------------------------------------------------------------------------
# versions
# ---------------------------------------------------------------------------

def release_tuple(version: str) -> Tuple[int, int, int]:
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)$", version)
    if not m:
        raise ValueError(f"not a release version: {version!r}")
    return int(m[1]), int(m[2]), int(m[3])


def stable_versions(versions: Iterable[str]) -> List[Tuple[int, int, int]]:
    out = []
    for v in versions:
        try:
            out.append(release_tuple(v))
        except ValueError:
            continue
    return out


def prerelease_numbers(base: str, pypi: Iterable[str], npm: Iterable[str]) -> List[int]:
    """Prerelease counters already used for `base`, on either registry."""
    found = []
    py = re.compile(rf"^{re.escape(base)}b(\d+)$")
    js = re.compile(rf"^{re.escape(base)}-beta\.(\d+)$")
    for v in pypi:
        if m := py.match(v):
            found.append(int(m[1]))
    for v in npm:
        if m := js.match(v):
            found.append(int(m[1]))
    return found


@dataclass(frozen=True)
class LibVersion:
    py: str
    npm: str
    dist_tag: str


def plan_prerelease(checked_in: str, pypi: Sequence[str], npm: Sequence[str]) -> LibVersion:
    """The next prerelease: of the checked-in version if it is unreleased, else of the next patch."""
    released = stable_versions(pypi) + stable_versions(npm)
    latest = max(released) if released else (0, 0, 0)
    base_t = release_tuple(checked_in)
    if base_t <= latest:
        base_t = (latest[0], latest[1], latest[2] + 1)
    base = ".".join(map(str, base_t))
    n = max(prerelease_numbers(base, pypi, npm), default=0) + 1
    return LibVersion(py=f"{base}b{n}", npm=f"{base}-beta.{n}", dist_tag="next")


def plan_stable(tag: str, pypi: Sequence[str], npm: Sequence[str]) -> LibVersion:
    m = STABLE_TAG.match(tag)
    if not m:
        raise ValueError(f"{tag!r} is not a release tag (vX.Y.Z)")
    version = f"{m[1]}.{m[2]}.{m[3]}"
    if version in pypi or version in npm:
        raise ValueError(f"{version} is already published")
    released = stable_versions(pypi) + stable_versions(npm)
    if released and release_tuple(version) <= max(released):
        raise ValueError(f"{version} is not newer than the latest release "
                         f"{'.'.join(map(str, max(released)))}")
    return LibVersion(py=version, npm=version, dist_tag="latest")


def next_browser_release(upstream_release: str, tags: Iterable[str]) -> str:
    """The first unused release number: never below upstream.sh's, never reused.

    Numbers are global across Firefox versions, as they always have been
    (beta.30 on 152.0.4, then beta.31 ...), so every tag counts.
    """
    m = re.match(r"^([a-z]+)\.(\d+)$", upstream_release)
    if not m:
        raise ValueError(f"cannot number releases after {upstream_release!r}")
    prefix, floor = m[1], int(m[2])
    used = [int(t["n"]) for t in (_BROWSER_TAG.match(x) for x in tags)
            if t and t["prefix"] == prefix]
    return f"{prefix}.{max([floor] + [u + 1 for u in used])}"


def browser_interface(root: Path = REPO_ROOT) -> int:
    """The browser interface this tree builds (browser/INTERFACE).

    Drivers accept browsers from their MIN_INTERFACE up to their INTERFACE
    (camoufox/__version__.py in camoucore); the browser declares its own here.
    """
    lines = [ln.strip() for ln in (root / "browser" / "INTERFACE").read_text(encoding="utf-8").splitlines()]
    values = [ln for ln in lines if ln and not ln.startswith("#")]
    if len(values) != 1 or not values[0].isdigit():
        raise ValueError("browser/INTERFACE must hold one integer")
    return int(values[0])


# ---------------------------------------------------------------------------
# the driver the wrapper pins
# ---------------------------------------------------------------------------

# A requirement on camoucore, maybe with extras and a version or a direct URL;
# not the console script's "camoucore.camoucat.__main__:cli".
_PY_DRIVER_PIN = re.compile(r'"camoucore(?:\[[^\]]*\])?\s*((?:[<>=!~@][^"]*)?)"')

# This fork's driver: coffeegrind123/camoucore, which publishes no registry
# packages, so the wrapper pins it by commit. PyPI's and npm's camoucore are
# upstream's (CamouBrowser/camoucore: telemetry, none of this fork's launcher
# changes), so a registry pin is refused rather than tolerated.
DRIVER_REPOSITORY = "coffeegrind123/camoucore"
_GIT_DRIVER_PIN = re.compile(
    r"@\s*git\+https://github\.com/" + re.escape(DRIVER_REPOSITORY)
    + r"(?:\.git)?@(?P<commit>[0-9a-f]{40})#subdirectory=python"
)


def driver_version(root: Path = REPO_ROOT) -> str:
    """The coffeegrind123/camoucore commit the wrapper pins, checked everywhere.

    pyproject.toml pins camoucore in `dependencies` and again in each extra,
    each by git URL at one full commit of this fork's camoucore, and
    ci/driver-ref names that same commit, so CI tests the driver `pip install`
    of the wrapper resolves. npm/package.json cannot name a git subdirectory,
    so it keeps an exact camoucore version (satisfied in CI by the ci/driver-ref
    install) and its playwright-core peer. The two copies of the browser pin
    must agree too.
    """
    pins = [m[1].strip() for m in _PY_DRIVER_PIN.finditer((root / "pyproject.toml").read_text(encoding="utf-8"))]
    if not pins:
        raise ValueError(f"pyproject.toml does not depend on {DRIVER_PACKAGE}")
    bad = [p or "(no version)" for p in pins if not _GIT_DRIVER_PIN.fullmatch(p)]
    if bad:
        raise ValueError(
            f"pyproject.toml pins {DRIVER_PACKAGE} {', '.join(bad)}; only "
            f"@ git+https://github.com/{DRIVER_REPOSITORY}@<full commit>#subdirectory=python "
            f"is allowed (the registries' {DRIVER_PACKAGE} is upstream's)"
        )
    commits = {_GIT_DRIVER_PIN.fullmatch(p)["commit"] for p in pins}
    if len(commits) != 1:
        raise ValueError(f"pyproject.toml pins {DRIVER_PACKAGE} at {sorted(commits)}; pin one commit")
    commit = commits.pop()
    ref = driver_ref(root)
    if ref != commit:
        raise ValueError(f"ci/driver-ref names {ref or 'nothing'} but pyproject.toml pins "
                         f"{DRIVER_REPOSITORY}@{commit}; CI must test the commit the wrapper pins")
    pkg = json.loads((root / NPM_DIR / "package.json").read_text(encoding="utf-8"))
    npm = pkg.get("dependencies", {}).get(DRIVER_PACKAGE)
    if npm is None:
        raise ValueError(f"{NPM_DIR}/package.json does not depend on {DRIVER_PACKAGE}")
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?", npm):
        raise ValueError(f"{NPM_DIR}/package.json pins {DRIVER_PACKAGE} {npm!r}; only an exact X.Y.Z is allowed")
    if "playwright-core" not in pkg.get("peerDependencies", {}):
        raise ValueError(f"{NPM_DIR}/package.json lost its playwright-core peer dependency")
    pins = {rel: (root / rel).read_bytes() for rel in PIN_PATHS}
    if len(set(pins.values())) != 1:
        raise ValueError(f"{' and '.join(PIN_PATHS)} differ; they are one pin (ci.release stamp writes both)")
    return commit


def driver_ref(root: Path = REPO_ROOT) -> Optional[str]:
    """The camoucore ref in ci/driver-ref, or None when CI uses the pinned release.

    This fork always sets it, to the commit the wrapper pins (driver_version).
    """
    from camou_browser_ci import pair

    return pair.driver_ref(root) or None


def driver_published(version: str) -> List[str]:
    """The registries that lack camoucore `version` (empty when both have it).

    Upstream tooling: this fork pins a commit, not a registry version, and
    wrapper_blocker() refuses before it would ask (ci/driver-ref is always set).
    """
    import urllib.error

    missing = []
    py_version = version.replace("-beta.", "b")
    for name, url in (("PyPI", f"https://pypi.org/pypi/{DRIVER_PACKAGE}/{py_version}/json"),
                      ("npm", f"https://registry.npmjs.org/{DRIVER_PACKAGE}/{version}")):
        try:
            http_json(url)
        except urllib.error.HTTPError as err:
            if err.code != 404:
                raise
            missing.append(name)
    return missing


def wrapper_blocker(root: Path = REPO_ROOT, published=driver_published) -> Optional[str]:
    """Why the wrapper cannot be published from `root` now, or None.

    A wrapper names camoucore by exact version, so publishing one whose
    camoucore is not on both registries ships a package nobody can install; and
    while ci/driver-ref is set, CI tested an unreleased camoucore ref, not that pin.
    """
    ref = driver_ref(root)
    if ref:
        return (f"ci/driver-ref names camoucore {ref}: CI tested an unreleased camoucore. Release "
                f"camoucore, pin it in pyproject.toml and {NPM_DIR}/package.json, and delete ci/driver-ref")
    try:
        version = driver_version(root)
    except ValueError as err:
        return str(err)
    missing = published(version)
    if missing:
        return f"{DRIVER_PACKAGE} {version} is not published on {' or '.join(missing)}"
    return None


def manifest(tag: str, digest: str, commit: str, ubo: Optional[dict] = None) -> dict:
    """What every browser release carries as its manifest.json asset.

    The libraries read `interface` to refuse a browser they cannot drive.
    `ubo` records the uBlock Origin release the builds bundle (its version, AMO
    url and sha256), the pin in browser/scripts/data/ubo.json.
    """
    out = {"schema": 1, "tag": tag, "source_digest": digest, "commit": commit,
           "interface": browser_interface()}
    if ubo:
        out["ubo"] = ubo
    return out


def release_manifest(rel: dict) -> Optional[dict]:
    """A release's manifest.json, or None for a release published without one.

    A release dict may carry it pre-fetched under "manifest" (the tests do);
    otherwise the asset is downloaded. The repository is public, so no token is
    sent -- the download redirects to a host that must not receive it.
    """
    if "manifest" in rel:
        return rel["manifest"]
    asset = next((a for a in rel.get("assets") or [] if a.get("name") == MANIFEST_ASSET), None)
    if asset is None:
        return None
    return http_json(asset["browser_download_url"])


def paired_release(releases: Sequence[dict], digest: str) -> Optional[dict]:
    """The newest published browser release built from these sources."""
    for rel in releases:  # the API lists newest first
        if rel.get("draft"):
            continue
        found = release_manifest(rel)
        if found and found.get("source_digest") == digest:
            return rel
    return None


def library_version_key(tag: str) -> Optional[Tuple[int, int, int, float]]:
    """Version order for a library tag: 0.5.7b1 < 0.5.7b2 < 0.5.7 < 0.5.8b1."""
    m = LIBRARY_TAG.match(tag)
    if not m:
        return None
    return int(m[1]), int(m[2]), int(m[3]), float(m[4]) if m[4] else float("inf")


def last_library_tag(tags: Iterable[str]) -> Optional[str]:
    keyed = [(k, t) for t in tags if (k := library_version_key(t))]
    return max(keyed)[1] if keyed else None


def train_promotion(tags: Iterable[str]) -> Optional[Tuple[str, str]]:
    """The library prerelease the train promotes, and the stable tag it becomes.

    None when the newest library tag is already a stable release: nothing was
    cut since the last promotion.
    """
    last = last_library_tag(tags)
    m = LIBRARY_TAG.match(last or "")
    if not m or m[4] is None:
        return None
    return last, f"v{m[1]}.{m[2]}.{m[3]}"


def is_library_source(rel: str) -> bool:
    """Whether a change to `rel` changes what a library release would ship."""
    return (rel in LIBRARY_FILES or rel.split("/", 1)[0] in LIBRARY_DIRS
            or is_browser_source(rel))


def is_browser_source(rel: str) -> bool:
    """Whether a repo-relative path goes into the browser (as source_digest counts it)."""
    if rel in NON_NATIVE_SCRIPTS:
        return False
    return rel in BROWSER_FILES or rel.startswith(tuple(f"{d}/" for d in BROWSER_DIRS))


@dataclass(frozen=True)
class Pairing:
    release: Optional[dict]
    why: str
    ahead: Tuple[str, ...] = ()


def find_paired(releases: Sequence[dict], root: Path = REPO_ROOT) -> Pairing:
    """The published browser release built from the sources at `root`, and why.

    A release built by release.yml carries its source digest in its manifest.json,
    and a match there is exact. Releases cut before the manifest existed (up to and
    including v156.0.1-beta.32) are found the way tests.yml used to find them:
    the tag upstream.sh names, published, with no browser source changed since.
    Anything else -- a draft, a tag that was never released, or a base branch
    whose browser sources moved past every release -- pairs with nothing, and
    the caller builds.
    """
    digest = source_digest(root)
    found = paired_release(releases, digest)
    if found:
        return Pairing(found, f"{found['tag_name']} carries source digest {digest}")

    up = read_upstream_sh(root / "browser" / "upstream.sh")
    tag = f"v{up['version']}-{up['release']}"
    rel = next((r for r in releases if r.get("tag_name") == tag), None)
    if rel is None or rel.get("draft"):
        return Pairing(None, f"no published release {tag}, and none carries source digest {digest}")
    if not run(["git", "rev-parse", "-q", "--verify", f"refs/tags/{tag}"], cwd=root).ok:
        return Pairing(None, f"release {tag} is published but its tag is not in this checkout")
    diff = run(["git", "diff", "--name-only", tag, "HEAD"], cwd=root, check=True).stdout.split()
    ahead = tuple(sorted(f for f in diff if is_browser_source(f)))
    if ahead:
        return Pairing(None, f"the browser sources differ from {tag} in {len(ahead)} files", ahead)
    return Pairing(rel, f"no browser source differs from {tag}")


# ---------------------------------------------------------------------------
# is a built package new?
# ---------------------------------------------------------------------------

_PY_VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:b(\d+))?$")
_NPM_VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-beta\.(\d+))?$")


def newest_version(versions: Iterable[str], spelling: "re.Pattern[str]") -> Optional[str]:
    """The highest version in `spelling` (PyPI's or npm's), a prerelease below its release.

    Versions in any other form are ignored: this package has never published one,
    and guessing how one orders is worse than leaving it out.
    """
    keyed = []
    for v in versions:
        if m := spelling.match(v):
            keyed.append(((int(m[1]), int(m[2]), int(m[3]), float(m[4]) if m[4] else float("inf")), v))
    return max(keyed)[1] if keyed else None


def package_files(path: Path, version: str) -> dict:
    """{name: bytes} for a wheel or an npm tarball, with its own version taken out.

    What is compared is what a user installs, so the version -- which every
    release changes -- is replaced by a placeholder wherever it appears (the
    dist-info directory, METADATA, package.json, the version module), and the
    wheel's RECORD, which only hashes the other files, is left out.
    """
    import tarfile
    import zipfile

    files: dict = {}
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                if not name.endswith("/"):
                    files[name] = z.read(name)
    else:
        with tarfile.open(path) as t:
            for member in t.getmembers():
                if member.isfile():
                    files[member.name] = t.extractfile(member).read()
    old = version.encode()
    out = {}
    for name, data in files.items():
        name = name.replace(version, "@VERSION@")
        if name.endswith(".dist-info/RECORD"):
            continue
        out[name] = data.replace(old, b"@VERSION@")
    return out


def package_diff(built: dict, published: dict) -> List[str]:
    """Names that differ between two package_files() results, sorted."""
    return sorted(n for n in set(built) | set(published) if built.get(n) != published.get(n))


def _download(url: str, dest: Path) -> Path:
    import urllib.request

    req = urllib.request.Request(url, headers={"User-Agent": "camoufox-harness"})
    with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310
        dest.write_bytes(resp.read())
    return dest


def published_wheel(package: str, version: str, dest: Path) -> Path:
    urls = http_json(f"https://pypi.org/pypi/{package}/{version}/json")["urls"]
    wheels = [u for u in urls if u.get("packagetype") == "bdist_wheel"]
    if len(wheels) != 1:
        die(f"{package} {version} has {len(wheels)} wheels on PyPI; expected one")
    return _download(wheels[0]["url"], dest / wheels[0]["filename"])


def published_tarball(package: str, version: str, dest: Path) -> Path:
    meta = http_json(f"https://registry.npmjs.org/{package}/{version}")
    return _download(meta["dist"]["tarball"], dest / f"published-{version}.tgz")


def changed_since_published(built: Path, built_version: str, published: Sequence[str],
                            spelling: "re.Pattern[str]", fetch, what: str) -> Tuple[bool, str]:
    """Whether `built` differs from the newest version of it on its registry."""
    import tempfile

    newest = newest_version(published, spelling)
    if newest is None:
        return True, f"{what}: nothing published yet"
    with tempfile.TemporaryDirectory() as tmp:
        theirs = package_files(fetch(newest, Path(tmp)), newest)
    diff = package_diff(package_files(built, built_version), theirs)
    if not diff:
        return False, f"{what}: identical to {newest}, which is already published"
    shown = ", ".join(diff[:5]) + (f" and {len(diff) - 5} more" if len(diff) > 5 else "")
    return True, f"{what}: {len(diff)} files differ from {newest}: {shown}"


# ---------------------------------------------------------------------------
# I/O
# ---------------------------------------------------------------------------

def github_releases(repo: str) -> List[dict]:
    out: List[dict] = []
    for page in range(1, 11):
        batch = http_json(f"https://api.github.com/repos/{repo}/releases?per_page=100&page={page}",
                          headers=gh_headers())
        out += batch
        if len(batch) < 100:
            break
    return out


def registry_versions(packages: Sequence[str] = (PYPI_PROJECT,)) -> Tuple[List[str], List[str]]:
    """Every version of `packages` on PyPI, and on npm (each list may repeat one)."""
    import urllib.error

    def fetch(url: str, key: str) -> List[str]:
        try:
            return list(http_json(url).get(key, {}))
        except urllib.error.HTTPError as err:
            if err.code == 404:  # never published
                return []
            raise

    return ([v for p in packages for v in fetch(f"https://pypi.org/pypi/{p}/json", "releases")],
            [v for p in packages for v in fetch(f"https://registry.npmjs.org/{p}", "versions")])


def checked_in_version() -> str:
    m = re.search(r'^version = "([^"]+)"', PYPROJECT.read_text(), re.M)
    if not m:
        die("pyproject.toml has no version")
    return m[1]


def repo_name() -> str:
    return os.environ.get("GITHUB_REPOSITORY") or "daijro/camoufox"


def browser_source_name(repository: Optional[str] = None) -> str:
    """The repos.yml source name for the repository running the release."""
    source = (repository or repo_name()).lower()
    try:
        return BROWSER_SOURCE_NAMES[source]
    except KeyError:
        die(f"{source} has no browser source name; add it to repos.yml and BROWSER_SOURCE_NAMES")


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------

def require_no_regressions() -> None:
    """No open issue carries the regression label, and the label exists.

    A missing label would make the query come back empty, which reads as "no
    regressions" when nobody could have marked one.
    """
    import urllib.error

    base = f"https://api.github.com/repos/{repo_name()}"
    try:
        http_json(f"{base}/labels/{REGRESSION_LABEL}", headers=gh_headers())
    except urllib.error.HTTPError as err:
        if err.code == 404:
            die(f"the '{REGRESSION_LABEL}' label does not exist, so no issue can hold a promotion; create it")
        raise
    issues = http_json(f"{base}/issues?labels={REGRESSION_LABEL}&state=open&per_page=100",
                       headers=gh_headers())
    if issues:
        die(f"not promoting while issues labelled '{REGRESSION_LABEL}' are open: "
            + ", ".join(f"#{i['number']}" for i in issues))


def cmd_target(_: argparse.Namespace) -> int:
    """The commit this run releases and, for a promotion, the stable tag it gets.

    A tag, pushed or dispatched on, names both. A dispatch on main cuts main as
    it is. The scheduled train releases nothing itself: it names the newest
    library prerelease, at the commit it was cut from, as `train_sha` and
    `train_tag` (or nothing when none was cut since the last promotion), and
    the hand-off job dispatches the promotion on that tag, so it runs that
    commit's own workflow and ci/ rather than main's, which may have outgrown it.
    """
    event, ref = os.environ["GITHUB_EVENT_NAME"], os.environ["GITHUB_REF"]
    if event == "push" or (event == "workflow_dispatch" and ref.startswith("refs/tags/")):
        set_output("sha", os.environ["GITHUB_SHA"])
        set_output("tag", os.environ["GITHUB_REF_NAME"])
        return 0
    if event == "workflow_dispatch":
        if ref != "refs/heads/main":
            die(f"a prerelease is cut from main only, not {ref}")
        set_output("sha", os.environ["GITHUB_SHA"])
        return 0
    tags = run(["git", "tag", "-l", "v*"], cwd=REPO_ROOT, check=True).stdout.split()
    found = train_promotion(tags)
    if found is None:
        log("nothing to promote: no library prerelease was cut since the last stable release")
        return 0
    prerelease, tag = found
    require_no_regressions()
    sha = run(["git", "rev-list", "-n", "1", prerelease], cwd=REPO_ROOT, check=True).stdout.strip()
    log(f"handing {prerelease} ({sha[:10]}) to its own workflow to promote as {tag}")
    set_output("train_sha", sha)
    set_output("train_tag", tag)
    return 0


def cmd_browser_plan(_: argparse.Namespace) -> int:
    digest = source_digest()
    pairing = find_paired(github_releases(repo_name()))
    found = pairing.release
    set_output("digest", digest)
    if found:
        log(f"{found['tag_name']} was built from these sources ({pairing.why}); no browser build needed")
        set_output("build", "false")
        set_output("tag", found["tag_name"])
        return 0
    up = read_upstream_sh()
    tags = run(["git", "tag", "-l", "v*"], cwd=REPO_ROOT, check=True).stdout.split()
    release = next_browser_release(up["release"], tags)
    tag = f"v{up['version']}-{release}"
    log(f"browser sources changed: building {tag}")
    set_output("build", "true")
    set_output("tag", tag)
    set_output("release", release)
    return 0


def cmd_set_build(args: argparse.Namespace) -> int:
    """upstream.sh names TAG's release number -- in the working tree only.

    The tag points at the tested main commit, whose upstream.sh names the floor
    the number was allocated from; the build takes the number from the tag.
    """
    m = _BROWSER_TAG.match(args.tag)
    if not m:
        die(f"{args.tag!r} is not a browser release tag")
    up = read_upstream_sh()
    if m["version"] != up["version"]:
        die(f"{args.tag} is Firefox {m['version']}, but upstream.sh builds {up['version']}")
    path = BROWSER_ROOT / "upstream.sh"
    path.write_text(re.sub(r"^release=.*$", f"release={m['prefix']}.{m['n']}", path.read_text(), flags=re.M))
    log(f"upstream.sh: release={m['prefix']}.{m['n']}")
    return 0


def cmd_manifest(args: argparse.Namespace) -> int:
    ubo = json.loads(args.ubo) if args.ubo else None
    print(json.dumps(manifest(args.tag, args.digest, args.commit, ubo), indent=2))
    return 0


def _releases(args: argparse.Namespace) -> List[dict]:
    if getattr(args, "releases", None):
        return json.loads(Path(args.releases).read_text(encoding="utf-8"))
    return github_releases(repo_name())


def cmd_paired(args: argparse.Namespace) -> int:
    pairing = find_paired(_releases(args), Path(args.root).resolve())
    for rel in pairing.ahead:
        print(f"  {rel}")
    found = pairing.release
    if not found:
        die(f"no browser release was built from these sources: {pairing.why}. "
            "If this commit changed the browser, its build has failed or not finished; "
            "see that commit's run of the Release workflow.")
    log(f"paired with {found['tag_name']}: {pairing.why}")
    set_output("browser_tag", found["tag_name"])
    set_output("browser_prerelease", "true" if found.get("prerelease") else "false")
    return 0


def cmd_lib_plan(args: argparse.Namespace) -> int:
    # Every name counts: a version one of them already has is never reused.
    pypi, npm = registry_versions((PYPI_PROJECT, *ALIASES))
    try:
        plan = (plan_prerelease(checked_in_version(), pypi, npm) if args.channel == "prerelease"
                else plan_stable(args.tag, pypi, npm))
    except ValueError as err:
        die(str(err))
    set_output("py_version", plan.py)
    set_output("npm_version", plan.npm)
    set_output("dist_tag", plan.dist_tag)
    root = Path(args.root).resolve()
    publish = True
    if args.channel == "prerelease":
        publish, why = library_changed(root)
        log(why)
    if publish:
        blocker = wrapper_blocker(root)
        if blocker and args.channel == "stable":
            die(f"cannot release {PYPI_PROJECT} {plan.py}: {blocker}")
        if blocker:
            log(f"no library prerelease: {blocker}", level="WARN")
            publish = False
    set_output("publish", "true" if publish else "false")
    return 0


def library_changed(root: Path = REPO_ROOT) -> Tuple[bool, str]:
    """Whether HEAD ships anything the last library release did not.

    A docs- or CI-only merge publishes no library prerelease: it would be the
    same package under a new number.
    """
    tags = run(["git", "tag", "-l", "v*"], cwd=root, check=True).stdout.split()
    last = last_library_tag(tags)
    if last is None:
        return True, "no library release is tagged yet"
    diff = run(["git", "diff", "--name-only", last, "HEAD"], cwd=root, check=True).stdout.split()
    changed = sorted(f for f in diff if is_library_source(f))
    if not changed:
        return False, f"nothing a library release ships has changed since {last}"
    return True, f"{len(changed)} shipped files changed since {last}, e.g. {', '.join(changed[:3])}"


def cmd_lib_diff(args: argparse.Namespace) -> int:
    """Which registries get this release: those whose package it actually changes.

    lib-plan only knows that something a library ships moved since the last
    release. Here the packages are built, so each is compared, file by file, with
    the newest version on its own registry. The Python package and the npm
    package ship different things (a change to the npm index alone leaves the
    wheel byte-identical), so each registry is decided on its own; the version counter
    stays shared, which is why a registry can skip a number. A stable tag always
    publishes both: it is the maintainer's explicit release. `--package` names
    the wrapper (camoucat, or an alias), each compared with its own registry pages.
    """
    if args.channel == "stable":
        set_output("publish_pypi", "true")
        set_output("publish_npm", "true")
        return 0
    name = args.package
    pypi, npm = registry_versions((name,))
    py, py_why = changed_since_published(Path(args.wheel), args.py_version, pypi, _PY_VERSION,
                                         lambda v, d: published_wheel(name, v, d), f"PyPI {name}")
    js, js_why = changed_since_published(Path(args.tarball), args.npm_version, npm, _NPM_VERSION,
                                         lambda v, d: published_tarball(name, v, d), f"npm {name}")
    log(py_why)
    log(js_why)
    set_output("publish_pypi", "true" if py else "false")
    set_output("publish_npm", "true" if js else "false")
    return 0


def is_gate_check(name: str) -> bool:
    """The test pipeline's gate, run directly or called by release.yml."""
    return name == GATE_CHECK or name.endswith(f" / {GATE_CHECK}")


def gate_passed(sha: str) -> bool:
    """The test pipeline's gate check passed on exactly this commit."""
    checks: List[dict] = []
    for page in range(1, 11):
        batch = http_json(
            f"https://api.github.com/repos/{repo_name()}/commits/{sha}/check-runs"
            f"?filter=latest&per_page=100&page={page}",
            headers=gh_headers(),
        ).get("check_runs", [])
        checks += batch
        if len(batch) < 100:
            break
    return any(is_gate_check(c.get("name", "")) and c.get("conclusion") == "success" for c in checks)


def _require_tested(sha: str) -> None:
    if not gate_passed(sha):
        die(f"'{GATE_CHECK}' has not passed on {sha[:10]}; nothing untested is released")


def _head() -> str:
    return run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, check=True).stdout.strip()


def cmd_check_promotable(args: argparse.Namespace) -> int:
    """A tag promotes only a main commit on which the test pipeline passed."""
    if not STABLE_TAG.match(args.tag):
        die(f"{args.tag!r} is not a release tag (vX.Y.Z); nothing to promote")
    sha = _head()
    if not run(["git", "merge-base", "--is-ancestor", sha, "origin/main"], cwd=REPO_ROOT).ok:
        die(f"{args.tag} points at {sha[:10]}, which is not on main")
    _require_tested(sha)
    return 0


def cmd_check_release(args: argparse.Namespace) -> int:
    """A browser tag builds only a main commit on which the test pipeline passed."""
    m = _BROWSER_TAG.match(args.tag)
    if not m:
        die(f"{args.tag!r} is not a browser release tag")
    up = read_upstream_sh()
    if m["version"] != up["version"] or f"{m['prefix']}.{m['n']}" != up["release"]:
        die(f"{args.tag} does not name browser {up['version']}-{up['release']} from upstream.sh")
    sha = _head()
    if not run(["git", "merge-base", "--is-ancestor", sha, "origin/main"], cwd=REPO_ROOT).ok:
        die(f"{args.tag} points at {sha[:10]}, which is not on main")
    _require_tested(sha)
    return 0


def cmd_tested(_: argparse.Namespace) -> int:
    """Whether main's own run already passed on the commit a cut releases, so the
    cut does not test it again."""
    set_output("passed", "true" if gate_passed(_head()) else "false")
    return 0


def pin_json(browser_tag: str, repo: str) -> str:
    m = _BROWSER_TAG.match(browser_tag)
    if not m:
        raise ValueError(f"{browser_tag!r} is not a browser release tag")
    return json.dumps({
        "tag": browser_tag,
        "repo": repo,
        "repo_name": browser_source_name(repo),
        "version": m["version"],
        "build": f"{m['prefix']}.{m['n']}",
    }, indent=2) + "\n"


def stamp_checkout(browser_tag: str, py_version: str, npm_version: str, repo: str,
                   root: Path = REPO_ROOT) -> None:
    """Write a release's versions and browser pin into the wrapper at `root`."""
    pin = pin_json(browser_tag, repo)
    for rel in PIN_PATHS:
        (root / rel).write_text(pin)
    pyproject = root / "pyproject.toml"
    pyproject.write_text(re.sub(r'^version = "[^"]+"', f'version = "{py_version}"',
                                pyproject.read_text(), count=1, flags=re.M))
    package_json = root / NPM_DIR / "package.json"
    pkg = json.loads(package_json.read_text())
    pkg["version"] = npm_version
    package_json.write_text(json.dumps(pkg, indent=2) + "\n")


def installed_pin_files() -> List[Path]:
    """Every installed browser-pin.json the launcher may read.

    The wrapper's camoucat_pin (the one that wins, and the one
    .github/actions/driver always installs), and camoucore's own copy beside
    camoucore.camoucat, which it falls back to without the wrapper.
    """
    from importlib.machinery import PathFinder

    # `python3 -m ci.release` puts the checkout first on sys.path, and the
    # checkout's own camoucat_pin is not what the launcher reads.
    search = [p for p in sys.path if Path(p or ".").resolve() != REPO_ROOT.resolve()]
    folders = []
    pin_spec = PathFinder.find_spec(PIN_PACKAGE, search)
    if pin_spec is not None and pin_spec.submodule_search_locations:
        folders += pin_spec.submodule_search_locations
    # The launcher's folder (camoucore.camoucat; camoucore.camoucat before
    # camoucore 0.8.0, after which that is an alias folder with no data) is
    # not always inside camoucore's folder: an editable install of a camoucore
    # checkout maps it from python/<launcher>/src through setuptools' import
    # finder, which PathFinder alone never consults. Each finder on
    # sys.meta_path is asked, as an import would, without running camoucore's
    # __init__.
    driver = PathFinder.find_spec(DRIVER_PACKAGE, search) or importlib.util.find_spec(DRIVER_PACKAGE)
    if driver is not None and driver.submodule_search_locations:
        for name in ("camoucat", "camoufox"):
            spec = None
            for finder in sys.meta_path:
                find = getattr(finder, "find_spec", None)
                spec = find(f"{DRIVER_PACKAGE}.{name}", list(driver.submodule_search_locations)) if find else None
                if spec is not None and spec.submodule_search_locations:
                    break
            if spec is not None and spec.submodule_search_locations and \
                    (Path(next(iter(spec.submodule_search_locations))) / "repos.yml").is_file():
                folders += spec.submodule_search_locations
                break
    found = []
    for loc in folders:
        pin = Path(loc) / "browser-pin.json"
        if pin.exists() and pin.resolve() != PIN_FILE.resolve():
            found.append(pin)
    return found


def cmd_stamp(args: argparse.Namespace) -> int:
    if (args.py_version is None) != (args.npm_version is None):
        die("stamp takes both --py-version and --npm-version (a release), or neither (the installed driver)")
    try:
        if args.py_version is not None:
            stamp_checkout(args.browser_tag, args.py_version, args.npm_version, repo_name())
            log(f"stamped {PYPI_PROJECT} {args.py_version} / {NPM_PACKAGE} {args.npm_version} "
                f"with browser {args.browser_tag}")
            return 0
        pin = pin_json(args.browser_tag, repo_name())
    except ValueError as err:
        die(str(err))
    files = installed_pin_files()
    if not files:
        die(f"no installed {PYPI_PROJECT} driver carries a browser-pin.json (install it with .github/actions/driver)")
    for f in files:
        f.write_text(pin)
        log(f"{f}: pinned to browser {args.browser_tag}")
    return 0


def cmd_driver(_: argparse.Namespace) -> int:
    """Print the camoucore commit the wrapper pins (checking the pins agree)."""
    try:
        version = driver_version()
    except ValueError as err:
        die(str(err))
    print(version)
    set_output("driver_version", version)
    log(f"CI installs {DRIVER_REPOSITORY}@{version} (ci/driver-ref), the commit the wrapper pins")
    return 0


# The package's name, but not inside a URL (the repository, the website).
_PACKAGE_NAME = re.compile(rf"https?://[^\s\"'()<>\[\]]+|\b{PYPI_PROJECT}")
# Copied as they are: the READMEs describe the product; the licences are the same licence.
VERBATIM = ("README.md", "LICENSE")


def alias_wrapper(name: str, out: Path, root: Path = REPO_ROOT) -> List[Path]:
    """Write the wrapper at `root` into `out` as the package `name`, an old name
    of it, and list what it wrote.

    Every file the wrapper is made of (ci.check_no_driver's list, the
    pyproject.toml and its README) but the browser pin is renamed in its path
    and its text, lowercase `camoucat` only, so the alias is camoucore.<name>,
    which warns that the name is now camoucat. The alias __init__.py names no
    package, so it stays camoucore's wrapper-init.py byte for byte. As
    camoucore's RELEASING.md has an old name's wrapper, it depends on
    `camoucat` at its own version instead of on camoucore, and ships no pin:
    the camoucat it installs has both.
    """
    from .check_no_driver import WRAPPER

    def rename(text: str) -> str:
        return _PACKAGE_NAME.sub(lambda m: name if m[0] == PYPI_PROJECT else m[0], text)

    py_version = re.search(r'^version = "([^"]+)"', (root / "pyproject.toml").read_text(encoding="utf-8"), re.M)[1]
    npm_version = json.loads((root / NPM_DIR / "package.json").read_text(encoding="utf-8"))["version"]
    written = []
    for rel in ["pyproject.toml", "README.md", *sorted(f for files in WRAPPER.values() for f in files)]:
        if rel in PIN_PATHS or rel == f"{PIN_PACKAGE}/__init__.py":
            continue
        data = (root / rel).read_bytes()
        if Path(rel).name not in VERBATIM:
            text = data.decode("utf-8")
            if rel == "pyproject.toml":
                text = re.sub(rf', \{{ include = "{PIN_PACKAGE}" \}}', "", text)
                text = re.sub(rf"^include = .*{PIN_PACKAGE}.*\n", "", text, flags=re.M)
                # Its comment describes the checked-in wrapper; this one is generated.
                text = (f"# The `{name}` package: `{PYPI_PROJECT}` under its old name, written by\n"
                        f"# `python3 -m ci.release alias` from the {PYPI_PROJECT} wrapper's pyproject.toml.\n"
                        + rename(re.sub(r"\A(#.*\n)+", "", text)))
                text = re.sub(r'"camoucore(\[[^\]]*\])?==[^"]*"', rf'"{PYPI_PROJECT}\1=={py_version}"', text)
                # This fork pins camoucore by git URL; the old name depends on
                # camoucat at its own version all the same.
                text = re.sub(r'"camoucore(\[[^\]]*\])? @ git\+[^"]*"', rf'"{PYPI_PROJECT}\1=={py_version}"', text)
            elif rel == f"{NPM_DIR}/package.json":
                pkg = json.loads(text)
                pkg["exports"] = {k: v for k, v in pkg["exports"].items() if PIN_PACKAGE not in k}
                pkg["files"] = [f for f in pkg["files"] if PIN_PACKAGE not in f]
                pkg = json.loads(rename(json.dumps(pkg)))
                pkg["//"] = (f"`{PYPI_PROJECT}` under its old name, written by `python3 -m ci.release alias` "
                             f"from the {PYPI_PROJECT} wrapper's package.json.")
                pkg["dependencies"] = {PYPI_PROJECT: npm_version}
                text = json.dumps(pkg, indent=2) + "\n"
            else:
                text = rename(text)
            data = text.encode("utf-8")
        dest = out / rename(rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        written.append(dest)
    return written


def cmd_alias(args: argparse.Namespace) -> int:
    out = Path(args.out)
    if out.exists() and any(out.iterdir()):
        die(f"{out} is not empty; the alias is written into a fresh directory")
    written = alias_wrapper(args.name, out)
    log(f"wrote the {args.name} wrapper ({len(written)} files) to {out}")
    return 0


def cmd_promote(_: argparse.Namespace) -> int:
    pairing = find_paired(github_releases(repo_name()))
    found = pairing.release
    if not found:
        die(f"no browser release was built from these sources: {pairing.why}")
    tag = found["tag_name"]
    if found.get("prerelease"):
        run(["gh", "release", "edit", tag, "--repo", repo_name(), "--prerelease=false", "--latest"],
            cwd=REPO_ROOT, check=True)
        log(f"{tag} is now the stable, latest browser release")
    else:
        log(f"{tag} is already a stable release")
    set_output("browser_tag", tag)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("target").set_defaults(fn=cmd_target)
    sub.add_parser("browser-plan").set_defaults(fn=cmd_browser_plan)
    p = sub.add_parser("set-build"); p.add_argument("--tag", required=True); p.set_defaults(fn=cmd_set_build)
    p = sub.add_parser("manifest"); p.add_argument("--tag", required=True); p.add_argument("--digest", required=True)
    p.add_argument("--commit", required=True)
    p.add_argument("--ubo", help="the bundled uBlock Origin release, as browser/scripts/fetch-ubo.py resolves it")
    p.set_defaults(fn=cmd_manifest)
    p = sub.add_parser("paired")
    p.add_argument("--root", default=str(REPO_ROOT), help="the checkout to pair (default: this one)")
    p.add_argument("--releases", metavar="JSON",
                   help="the releases as the GitHub API lists them, instead of asking it")
    p.set_defaults(fn=cmd_paired)
    p = sub.add_parser("lib-plan"); p.add_argument("--channel", choices=["prerelease", "stable"], required=True)
    p.add_argument("--tag")
    p.add_argument("--root", default=str(REPO_ROOT), help="the checkout to compare (default: this one)")
    p.set_defaults(fn=cmd_lib_plan)
    p = sub.add_parser("check-promotable"); p.add_argument("--tag", required=True)
    p.set_defaults(fn=cmd_check_promotable)
    p = sub.add_parser("check-release"); p.add_argument("--tag", required=True)
    p.set_defaults(fn=cmd_check_release)
    sub.add_parser("tested").set_defaults(fn=cmd_tested)
    p = sub.add_parser("stamp"); p.add_argument("--browser-tag", required=True)
    p.add_argument("--py-version"); p.add_argument("--npm-version")
    p.set_defaults(fn=cmd_stamp)
    sub.add_parser("promote").set_defaults(fn=cmd_promote)
    sub.add_parser("driver").set_defaults(fn=cmd_driver)
    p = sub.add_parser("lib-diff"); p.add_argument("--channel", choices=["prerelease", "stable"], required=True)
    p.add_argument("--wheel", required=True); p.add_argument("--tarball", required=True)
    p.add_argument("--py-version", required=True); p.add_argument("--npm-version", required=True)
    p.add_argument("--package", choices=(PYPI_PROJECT, *ALIASES), default=PYPI_PROJECT)
    p.set_defaults(fn=cmd_lib_diff)
    p = sub.add_parser("alias"); p.add_argument("--name", choices=ALIASES, required=True)
    p.add_argument("--out", required=True, help="an empty or missing directory")
    p.set_defaults(fn=cmd_alias)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
