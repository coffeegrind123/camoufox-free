"""Where the camoucat driver keeps its launcher data.

fonts.json, font-groups.json, font-bases.json, essential-fonts.json,
font-prefs.json and launcher-constants.json ship inside the launcher,
camoucore.camoucat (camoucore.camoucat before camoucore 0.8.0; the
`camoucore` package), whose source is python/camoucat/src in
https://github.com/coffeegrind123/camoucore. This repository does not carry
them (its `camoucat` package is only the release wrapper's stubs).

* Checks (verify-fonts.py, the tests) read the INSTALLED driver: package_dir().
* Generators (gen-fonts-json.py, gen-font-groups.py) read and write a camoucore
  CHECKOUT: camoucore_package_dir(). Name it with --camoucore DIR or the
  CAMOUCORE_DIR environment variable; the default is a `camoucore` directory
  beside this repository. Their output lands through a camoucore pull request,
  and reaches this repository's CI once that driver is released and pinned in
  packages/camoucat (or, before that, through ci/driver-ref).
"""

import importlib.util
import os
import sys
from pathlib import Path
from typing import Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
CAMOUCORE_ENV = "CAMOUCORE_DIR"
# The launcher's names in camoucore, newest first: camoucat since camoucore
# 0.8.0, whose camoucore.camoufox is an alias folder holding no data, and
# camoufox before it. The launcher's own folder holds its repos.yml.
LAUNCHER_NAMES = ("camoucat", "camoufox")
LAUNCHER_MARKER = "repos.yml"


def package_dir() -> Path:
    """The installed driver package (CAMOUCAT_PACKAGE_DIR, or the old CAMOUFOX_PACKAGE_DIR, overrides it)."""
    override = os.environ.get("CAMOUCAT_PACKAGE_DIR") or os.environ.get("CAMOUFOX_PACKAGE_DIR")
    if override:
        return Path(override).resolve()
    # The launcher's data is in camoucore's launcher folder; the `camoucat` package is
    # the release wrapper's stubs, which carry none.
    found = launcher_dir()
    if found is None:
        raise SystemExit(
            "the camoucat driver (camoucore) is not installed; install it (see "
            "ci/README.md, 'The driver') or set CAMOUCAT_PACKAGE_DIR"
        )
    return found.resolve()


def launcher_dir() -> Optional[Path]:
    """The launcher's folder in camoucore (camoucore.camoucat, or
    camoucore.camoucat before the rename), found without importing camoucore.

    So this works before camoucore's own dependencies are installed. The
    subpackage is not always inside camoucore's folder: an editable install of
    a camoucore checkout maps it from python/<launcher>/src, through
    setuptools' import finder. Each finder on sys.meta_path is asked, as an
    import would.
    """
    parent = importlib.util.find_spec("camoucore")
    if parent is None or not parent.submodule_search_locations:
        return None
    for name in LAUNCHER_NAMES:
        for finder in sys.meta_path:
            find = getattr(finder, "find_spec", None)
            spec = find(f"camoucore.{name}", list(parent.submodule_search_locations)) if find else None
            if spec is not None and spec.submodule_search_locations:
                folder = Path(next(iter(spec.submodule_search_locations)))
                if (folder / LAUNCHER_MARKER).is_file():
                    return folder
                break
    return None


def _camoucore_arg() -> Optional[str]:
    """--camoucore DIR from the running script's command line, if given."""
    argv = sys.argv[1:]
    for i, arg in enumerate(argv):
        if arg == "--camoucore" and i + 1 < len(argv):
            return argv[i + 1]
        if arg.startswith("--camoucore="):
            return arg.split("=", 1)[1]
    return None


def camoucore_root() -> Path:
    """The camoucore checkout a generator writes into (it may not exist)."""
    root = _camoucore_arg() or os.environ.get(CAMOUCORE_ENV) or REPO_ROOT.parent / "camoucore"
    return Path(root).expanduser().resolve()


def camoucore_package_dir(required: bool = True) -> Optional[Path]:
    """The driver package inside the camoucore checkout, or None when absent
    and not `required`."""
    root = camoucore_root()
    for name in LAUNCHER_NAMES:
        pkg = root / "python" / name / "src"
        if (pkg / LAUNCHER_MARKER).is_file():
            return pkg
    if required:
        raise SystemExit(
            f"no camoucore checkout at {root} (no python/<launcher>/src with a {LAUNCHER_MARKER}). The "
            "generators write the driver's data files into camoucore "
            "(https://github.com/coffeegrind123/camoucore): clone it and pass "
            f"--camoucore DIR or set {CAMOUCORE_ENV}, then open a camoucore pull request "
            "with the result."
        )
    return None


def add_camoucore_argument(ap) -> None:
    """The --camoucore option every generator takes (read early by camoucore_root)."""
    ap.add_argument(
        "--camoucore", metavar="DIR",
        help=f"camoucore checkout to read and write the driver's data in "
             f"(default: ${CAMOUCORE_ENV}, else {REPO_ROOT.parent / 'camoucore'})",
    )
