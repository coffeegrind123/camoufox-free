"""The release plan: which versions a train or a tag publishes, and which browser they pair with."""

import argparse
import json
import re
import shutil
import tomllib

import pytest
import yaml

from ci import browser_inputs, check_no_driver, release
from ci._util import read_upstream_sh
from ci.release import (
    is_gate_check,
    last_library_tag,
    library_changed,
    next_browser_release,
    paired_release,
    plan_prerelease,
    plan_stable,
    train_promotion,
)

PYPI = ["0.5.5", "0.5.6", "0.5.6b1"]
NPM = ["0.5.6"]


def test_a_cut_prereleases_the_checked_in_version_when_it_is_unreleased():
    plan = plan_prerelease("0.5.7", PYPI, NPM)
    assert (plan.py, plan.npm, plan.dist_tag) == ("0.5.7b1", "0.5.7-beta.1", "next")


def test_prerelease_numbers_count_up_across_both_registries():
    assert plan_prerelease("0.5.7", PYPI + ["0.5.7b1", "0.5.7b2"], NPM).py == "0.5.7b3"
    assert plan_prerelease("0.5.7", PYPI, NPM + ["0.5.7-beta.4"]).npm == "0.5.7-beta.5"


def test_after_a_release_the_next_prerelease_is_of_the_next_patch():
    """Never 0.5.7b3 after 0.5.7 shipped: pip would rank it below the release."""
    plan = plan_prerelease("0.5.7", PYPI + ["0.5.7"], NPM + ["0.5.7"])
    assert plan.py == "0.5.8b1"


def test_a_tag_publishes_its_own_version_as_latest():
    plan = plan_stable("v0.5.7", PYPI, NPM)
    assert (plan.py, plan.npm, plan.dist_tag) == ("0.5.7", "0.5.7", "latest")


@pytest.mark.parametrize("tag,why", [
    ("v0.5.6", "already published"),
    ("v0.5.4", "not newer"),
    ("v156.0.1-beta.33", "not a release tag"),
    ("0.5.7", "not a release tag"),
])
def test_a_tag_that_cannot_be_a_release_is_refused(tag, why):
    with pytest.raises(ValueError, match=why):
        plan_stable(tag, PYPI, NPM)


def test_browser_release_numbers_are_global_and_never_reused():
    tags = ["v152.0.4-beta.30", "v152.0.4-beta.31", "v156.0.1-beta.33", "v152.0.2-alpha.1", "font-bundle-v1"]
    assert next_browser_release("beta.32", tags) == "beta.34"
    assert next_browser_release("beta.40", tags) == "beta.40"  # upstream.sh is the floor
    assert next_browser_release("beta.32", []) == "beta.32"


def _released(tag, digest, **extra):
    return {"tag_name": tag, "manifest": release.manifest(tag, digest, "0" * 40), **extra}


def test_a_library_pairs_with_the_newest_non_draft_release_from_its_sources():
    releases = [
        _released("v156.0.1-beta.35", "aaa", draft=True),
        _released("v156.0.1-beta.34", "bbb"),
        _released("v156.0.1-beta.33", "aaa"),
        {"tag_name": "v152.0.4-beta.31", "assets": []},  # before manifests
    ]
    assert paired_release(releases, "aaa")["tag_name"] == "v156.0.1-beta.33"
    assert paired_release(releases, "ccc") is None


def test_a_release_without_a_manifest_asset_is_not_downloaded(monkeypatch):
    monkeypatch.setattr(release, "http_json", lambda url: pytest.fail(f"fetched {url}"))
    assert release.release_manifest({"tag_name": "v152.0.4-beta.30", "assets": [{"name": "a.zip"}]}) is None


def test_library_tags_order_as_versions_and_never_as_browser_tags():
    tags = ["v0.5.7b1", "v0.5.7b10", "v0.5.7b2", "v0.5.6", "v156.0.1-beta.33", "font-bundle-v1"]
    assert last_library_tag(tags) == "v0.5.7b10"
    assert last_library_tag(tags + ["v0.5.7"]) == "v0.5.7"
    assert last_library_tag(["v156.0.1-beta.33"]) is None
    # a library prerelease tag must not take a browser release number
    assert next_browser_release("beta.32", ["v0.5.7b40"]) == "beta.32"


def test_the_train_promotes_the_newest_prerelease_to_its_own_version():
    tags = ["v0.5.7", "v0.5.8b1", "v0.5.8b2", "v156.0.1-beta.38"]
    assert train_promotion(tags) == ("v0.5.8b2", "v0.5.8")


@pytest.mark.parametrize("tags", [
    ["v0.5.7", "v0.5.8b1", "v0.5.8"],  # nothing was cut since the last promotion
    ["v156.0.1-beta.38"],
    [],
])
def test_the_train_promotes_nothing_without_a_new_prerelease(tags):
    assert train_promotion(tags) is None


def _labels_and_issues(label_exists, issues):
    import urllib.error

    def fake(url, **_):
        if "/labels/" in url:
            if not label_exists:
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            return {"name": release.REGRESSION_LABEL}
        return issues
    return fake


@pytest.mark.parametrize("label_exists, issues", [
    (False, []),  # a missing label would read as "no regressions"
    (True, [{"number": 900}]),
])
def test_the_train_refuses_to_promote_over_a_regression(monkeypatch, label_exists, issues):
    monkeypatch.setattr(release, "http_json", _labels_and_issues(label_exists, issues))
    with pytest.raises(SystemExit):
        release.require_no_regressions()


def test_the_train_promotes_when_no_regression_is_open(monkeypatch):
    monkeypatch.setattr(release, "http_json", _labels_and_issues(True, []))
    release.require_no_regressions()


def _target(monkeypatch, tmp_path, event, ref):
    out = tmp_path / "out"
    out.touch()
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_EVENT_NAME", event)
    monkeypatch.setenv("GITHUB_REF", ref)
    monkeypatch.setenv("GITHUB_REF_NAME", ref.rsplit("/", 1)[-1])
    monkeypatch.setenv("GITHUB_SHA", "a" * 40)
    release.cmd_target(argparse.Namespace())
    return dict(line.split("=", 1) for line in out.read_text().splitlines())


@pytest.mark.parametrize("event", ["push", "workflow_dispatch"])
def test_a_stable_tag_promotes_its_own_commit(monkeypatch, tmp_path, event):
    assert _target(monkeypatch, tmp_path, event, "refs/tags/v0.5.10") == {"sha": "a" * 40, "tag": "v0.5.10"}


def test_the_train_hands_its_promotion_to_the_prereleases_commit(monkeypatch, tmp_path):
    """The schedule runs main's workflow, which may call ci/ commands the
    prerelease's commit does not have (the train of 2026-12-01 failed on one), so
    it releases nothing itself: no `sha`, only what to hand off."""
    sha = "b" * 40

    def fake_run(cmd, **_):
        out = "v0.5.9\nv0.5.10b3\nv159.0-beta.44" if cmd[:2] == ["git", "tag"] else sha
        return argparse.Namespace(stdout=out, ok=True)

    monkeypatch.setattr(release, "run", fake_run)
    monkeypatch.setattr(release, "require_no_regressions", lambda: None)
    assert _target(monkeypatch, tmp_path, "schedule", "refs/heads/main") == {
        "train_sha": sha, "train_tag": "v0.5.10"}


def test_a_prerelease_is_cut_from_main_only(monkeypatch):
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("GITHUB_REF", "refs/heads/topic")
    with pytest.raises(SystemExit):
        release.cmd_target(argparse.Namespace())


def test_the_gate_check_is_found_when_release_yml_runs_the_tests():
    assert is_gate_check("All tests passed")
    assert is_gate_check("tests / All tests passed")
    assert not is_gate_check("Not All tests passed")


def _git(repo, *args):
    import subprocess

    return subprocess.run(["git", "-c", "user.email=ci@test", "-c", "user.name=ci", *args],
                          cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def library_repo(tmp_path):
    """A repo whose last library release, v0.5.7b1, is tagged on HEAD."""
    for rel in ("pyproject.toml", "npm/index.js", "npm/package.json", "camoucat/sync_api.py",
                "camoucat_pin/browser-pin.json", "README.md",
                "docs/a.md", "browser/patches/a.patch", "browser/upstream.sh"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("a\n")
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "released")
    _git(tmp_path, "tag", "v0.5.7b1")
    return tmp_path


@pytest.mark.parametrize("changed, publish", [
    ("docs/a.md", False),
    ("README.md", False),
    ("pyproject.toml", True),  # e.g. a new driver pin
    ("npm/index.js", True),
    ("npm/package.json", True),
    ("camoucat/sync_api.py", True),
    ("browser/patches/a.patch", True),  # a new browser means a new pin
])
def test_a_library_prerelease_is_published_only_when_what_it_ships_changed(library_repo, changed, publish):
    (library_repo / changed).write_text("b\n")
    _git(library_repo, "commit", "-qam", "change")
    assert library_changed(library_repo)[0] is publish


def test_the_first_library_prerelease_is_always_published(library_repo):
    _git(library_repo, "tag", "-d", "v0.5.7b1")
    assert library_changed(library_repo)[0] is True


def test_set_build_names_the_tags_release_in_the_working_tree_only(tmp_path, monkeypatch):
    shutil.copy(release.BROWSER_ROOT / "upstream.sh", tmp_path / "upstream.sh")
    monkeypatch.setattr(release, "BROWSER_ROOT", tmp_path)
    monkeypatch.setattr(release, "read_upstream_sh",
                        lambda: read_upstream_sh(tmp_path / "upstream.sh"))
    version = read_upstream_sh(tmp_path / "upstream.sh")["version"]

    release.cmd_set_build(argparse.Namespace(tag=f"v{version}-beta.77"))
    assert re.search(r"^release=beta\.77$", (tmp_path / "upstream.sh").read_text(), re.M)
    with pytest.raises(SystemExit):
        release.cmd_set_build(argparse.Namespace(tag="v1.0-beta.78"))  # another Firefox


def _copy_browser_inputs(tmp_path):
    root = tmp_path / "repo"
    for name in browser_inputs.BROWSER_DIRS:
        if (browser_inputs.REPO_ROOT / name).is_dir():
            shutil.copytree(browser_inputs.REPO_ROOT / name, root / name)
    for name in browser_inputs.BROWSER_FILES:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(browser_inputs.REPO_ROOT / name, root / name)
    return root


def test_the_source_digest_ignores_the_release_number_and_nothing_else(tmp_path):
    root = _copy_browser_inputs(tmp_path)
    before = browser_inputs.source_digest(root)
    up = root / "browser" / "upstream.sh"
    up.write_text(re.sub(r"^release=.*$", "release=beta.999", up.read_text(), flags=re.M))
    assert browser_inputs.source_digest(root) == before

    juggler = next((root / "browser" / "additions" / "juggler").rglob("*.js"))
    juggler.write_text(juggler.read_text() + "\n")
    assert browser_inputs.source_digest(root) != before, "a packaged resource is a browser source"

    up.write_text(up.read_text().replace("version=", "version=999", 1))
    assert browser_inputs.source_digest(root) != before


def _wrapper(tmp_path):
    root = tmp_path / "wrapper"
    for rel in ("pyproject.toml", *release.PIN_PATHS, "npm/package.json", "ci/driver-ref"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(release.REPO_ROOT / rel, root / rel)
    return root


def test_stamp_writes_the_pin_and_every_version(tmp_path):
    root = _wrapper(tmp_path)
    release.stamp_checkout("v156.0.1-beta.33", "0.5.8b2", "0.5.8-beta.2", "daijro/camoufox", root)

    for rel in release.PIN_PATHS:  # the PyPI package's and the npm package's
        assert json.loads((root / rel).read_text()) == {
            "tag": "v156.0.1-beta.33", "repo": "daijro/camoufox", "repo_name": "Official",
            "version": "156.0.1", "build": "beta.33",
        }, rel
    assert 'version = "0.5.8b2"' in (root / "pyproject.toml").read_text()
    pkg = json.loads((root / "npm/package.json").read_text())
    assert pkg["version"] == "0.5.8-beta.2"
    # Only the wrapper's own version moves; the camoucore pin stays exact.
    assert release.driver_version(root) == release.driver_version()


def test_a_fork_release_stamps_the_fork_source(tmp_path):
    root = _wrapper(tmp_path)
    release.stamp_checkout("v158.0-beta.33-cg.10", "0.5.8b2", "0.5.8-beta.2",
                           "coffeegrind123/camoufox-free", root)

    for rel in release.PIN_PATHS:
        assert json.loads((root / rel).read_text()) == {
            "tag": "v158.0-beta.33-cg.10",
            "repo": "coffeegrind123/camoufox-free",
            "repo_name": "CamoufoxFree",
            "version": "158.0",
            "build": "beta.33",
        }, rel


def test_every_release_source_name_exists_in_the_launcher_config():
    """The pin's repo_name is looked up in the driver's repos.yml, which lives
    in camoucore, not here, so this checks the installed driver (the static job
    installs it through .github/actions/driver before running ci/tests)."""
    try:
        from camoucore.camoucat.pkgman import RepoConfig
    except ImportError as e:
        pytest.fail(f"the camoucat driver (camoucore) is not installed ({e}); "
                    "BROWSER_SOURCE_NAMES is checked against its repos.yml. "
                    "Install it as .github/actions/driver does (ci/README.md, 'The driver').")

    for repository, source_name in release.BROWSER_SOURCE_NAMES.items():
        config = RepoConfig.find_by_name(source_name)
        assert config is not None, f"{source_name} is not a source in the driver's repos.yml"
        assert repository in (name.lower() for name in config.repos), (repository, config.repos)


def test_stamp_takes_both_versions_or_neither():
    with pytest.raises(SystemExit):
        release.cmd_stamp(argparse.Namespace(browser_tag="v156.0.1-beta.33", py_version="0.5.8",
                                             npm_version=None))


def test_the_pin_and_the_driver_agree_on_its_format(tmp_path):
    """What stamp writes is what the installed driver's loader reads."""
    browser_pin = pytest.importorskip("camoucat.browser_pin")
    root = _wrapper(tmp_path)
    release.stamp_checkout("v156.0.1-beta.33", "0.5.8", "0.5.8", "daijro/camoufox", root)
    pin = browser_pin.load_pin(root / "camoucat_pin" / "browser-pin.json")
    assert (pin.repo_name, pin.version, pin.build, pin.tag) == \
        ("official", "156.0.1", "beta.33", "v156.0.1-beta.33")


def test_a_release_tag_requires_the_passing_gate(monkeypatch):
    monkeypatch.setattr(release, "read_upstream_sh",
                        lambda: {"version": "158.0", "release": "beta.33"})
    monkeypatch.setattr(release, "_head", lambda: "a" * 40)
    checked = []
    monkeypatch.setattr(release, "_require_tested", checked.append)

    class Result:
        ok = True

    monkeypatch.setattr(release, "run", lambda *args, **kwargs: Result())

    release.cmd_check_release(argparse.Namespace(tag="v158.0-beta.33-cg.10"))
    assert checked == ["a" * 40]


_SHA = "0123456789abcdef0123456789abcdef01234567"
_OTHER_SHA = "fedcba9876543210fedcba9876543210fedcba98"


def _git_pin(sha=_SHA, repo="coffeegrind123/camoucore"):
    return f"@ git+https://github.com/{repo}@{sha}#subdirectory=python"


def test_the_checked_in_wrapper_is_unpinned_and_pins_this_forks_camoucore_by_commit():
    for rel in release.PIN_PATHS:
        assert json.loads((release.REPO_ROOT / rel).read_text()) == {}, f"{rel} is stamped only by a release"
    commit = release.driver_version()
    assert re.fullmatch(r"[0-9a-f]{40}", commit)
    assert release.driver_ref() == commit, "CI must test the camoucore commit the wrapper pins"
    # Both lines name camoucore itself, not a renamed or second package, and
    # both come from this fork's camoucore, never the registry's (upstream's).
    pyproject = (release.REPO_ROOT / "pyproject.toml").read_text()
    assert re.findall(r'"(camoucore[^"@=]*?)\s*@', pyproject) == ["camoucore", "camoucore[geoip]"]
    assert not re.search(r'"camoucore(\[[^\]]*\])?\s*[<>=!~]', pyproject), "a registry pin is upstream's camoucore"
    assert pyproject.count(f"github.com/coffeegrind123/camoucore@{commit}#subdirectory=python") == 2


def _pin_wrapper(root, py_pins, ref=_SHA, npm="0.6.2"):
    """Rewrite the wrapper's two camoucore pins, ci/driver-ref and the npm pin."""
    text = (root / "pyproject.toml").read_text()
    lines = iter(py_pins)
    text = re.sub(r'"(camoucore(?:\[[^\]]*\])?)\s*@[^"]*"', lambda m: f'"{m[1]} {next(lines)}"', text)
    (root / "pyproject.toml").write_text(text)
    (root / "ci" / "driver-ref").write_text(f"# a comment\n{ref}\n" if ref else "# nothing\n")
    pkg = json.loads((root / "npm/package.json").read_text())
    pkg["dependencies"]["camoucore"] = npm
    (root / "npm/package.json").write_text(json.dumps(pkg))


def test_a_commit_pin_that_driver_ref_names_is_accepted(tmp_path):
    root = _wrapper(tmp_path)
    _pin_wrapper(root, [_git_pin(), _git_pin()])
    assert release.driver_version(root) == _SHA


@pytest.mark.parametrize("py, ref, npm, why", [
    # PyPI's camoucore is upstream's: telemetry, none of this fork's changes.
    (["==0.6.2", "==0.6.2"], _SHA, "0.6.2", "registries' camoucore is upstream's"),
    ([_git_pin(repo="CamouBrowser/camoucore")] * 2, _SHA, "0.6.2", "only @ git"),
    ([_git_pin(sha="0123abc")] * 2, _SHA, "0.6.2", "full commit"),
    ([_git_pin(), _git_pin(sha=_OTHER_SHA)], _SHA, "0.6.2", "pin one commit"),
    ([_git_pin()] * 2, _OTHER_SHA, "0.6.2", "CI must test the commit the wrapper pins"),
    ([_git_pin()] * 2, None, "0.6.2", "ci/driver-ref names nothing"),
    ([_git_pin()] * 2, _SHA, "^0.6.2", "only an exact"),
])
def test_a_registry_loose_or_split_camoucore_pin_is_refused(tmp_path, py, ref, npm, why):
    root = _wrapper(tmp_path)
    _pin_wrapper(root, py, ref, npm)
    with pytest.raises(ValueError, match=re.escape(why)):
        release.driver_version(root)


def test_the_two_browser_pins_must_agree(tmp_path):
    root = _wrapper(tmp_path)
    (root / release.PIN_PATHS[1]).write_text('{"tag": "v1"}\n')
    with pytest.raises(ValueError, match="differ"):
        release.driver_version(root)


def test_the_npm_wrapper_keeps_playwright_core_a_peer(tmp_path):
    root = _wrapper(tmp_path)
    pkg = json.loads((root / "npm/package.json").read_text())
    del pkg["peerDependencies"]
    (root / "npm/package.json").write_text(json.dumps(pkg))
    with pytest.raises(ValueError, match="playwright-core"):
        release.driver_version(root)


def test_the_installed_wrapper_check_reads_the_commit_pin():
    """ci/check_wrapper.py runs on every driver install. It must see the git
    pin in the wrapper's metadata as the one camoucore pin, and the driver
    action must hand it the ci/driver-ref commit so a mismatch fails there."""
    # ci/check_wrapper.py runs camoucore's browser-ci check (at ci/browser-ci-ref).
    from camou_browser_ci import check_wrapper as check

    commit = release.driver_version()
    url = f"git+https://github.com/coffeegrind123/camoucore@{commit}#subdirectory=python"
    # As pip's metadata lists them (Requires-Dist).
    assert check.GIT_PIN.match(f"camoucore @ {url}")["commit"] == commit
    assert not check.GIT_PIN.match(f'camoucore[geoip] @ {url} ; extra == "geoip"')
    assert not check.GIT_PIN.match(f"camoucore @ {url.replace('coffeegrind123', 'CamouBrowser')}")
    action = (release.REPO_ROOT / ".github" / "actions" / "driver" / "action.yml").read_text(encoding="utf-8")
    assert "repository: coffeegrind123/camoucore" in action
    assert "--camoucore-commit" in action


def test_this_forks_wrapper_is_never_publishable_and_never_asks_a_registry(tmp_path):
    """lib-plan is upstream tooling. Here ci/driver-ref always names the pinned
    commit, so wrapper_blocker refuses before it would look a version up on
    PyPI or npm (where camoucore is upstream's)."""
    root = _wrapper(tmp_path)

    def published(version):
        pytest.fail(f"asked the registries about camoucore {version}")

    blocker = release.wrapper_blocker(root, published=published)
    assert blocker and f"ci/driver-ref names camoucore {release.driver_version(root)}" in blocker
    (root / "ci" / "driver-ref").write_text("# only a comment\n")
    assert "ci/driver-ref names nothing" in release.wrapper_blocker(root, published=published)


def _wheel(tmp_path, version, body=b"print('hi')\n"):
    import zipfile

    path = tmp_path / f"camoufox-{version}-py3-none-any.whl"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("camoucat/__init__.py", body)
        z.writestr(f"camoufox-{version}.dist-info/METADATA", f"Name: camoucat\nVersion: {version}\n")
        z.writestr(f"camoufox-{version}.dist-info/RECORD", f"camoucat/__init__.py,sha256={version}\n")
    return path


def _tarball(tmp_path, version, body=b"export {};\n"):
    import io
    import tarfile

    path = tmp_path / f"camoucat-camoufox-{version}.tgz"
    with tarfile.open(path, "w:gz") as t:
        for name, data in {"package/package.json": f'{{"version": "{version}"}}'.encode(),
                           "package/dist/index.js": body}.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return path


def test_the_newest_published_version_orders_prereleases_below_their_release():
    assert release.newest_version(["0.5.6", "0.5.7b1", "0.5.7b10", "0.5.7b2"], release._PY_VERSION) == "0.5.7b10"
    assert release.newest_version(["0.5.7b3", "0.5.7"], release._PY_VERSION) == "0.5.7"
    assert release.newest_version(["0.5.6", "0.5.7-beta.2", "0.1.19"], release._NPM_VERSION) == "0.5.7-beta.2"
    assert release.newest_version([], release._NPM_VERSION) is None


@pytest.mark.parametrize("build", [_wheel, _tarball])
def test_a_package_that_differs_only_in_its_version_is_not_new(tmp_path, build):
    (tmp_path / "old").mkdir()
    (tmp_path / "new").mkdir()
    old = build(tmp_path / "old", "0.5.7b2" if build is _wheel else "0.5.7-beta.2")
    new = build(tmp_path / "new", "0.5.7b3" if build is _wheel else "0.5.7-beta.3")
    changed = build(tmp_path / "new", "0.5.7b4" if build is _wheel else "0.5.7-beta.4", body=b"changed\n")
    spelling = release._PY_VERSION if build is _wheel else release._NPM_VERSION
    published = ["0.5.6", "0.5.7b2"] if build is _wheel else ["0.5.6", "0.5.7-beta.2"]

    def fetch(version, dest):
        assert version == published[-1], "compared with the newest published version"
        return old

    ver = lambda p: p.name.split("-")[1] if build is _wheel else p.name[len("camoucat-camoucat-"):-4]  # noqa: E731
    assert release.changed_since_published(new, ver(new), published, spelling, fetch, "x")[0] is False
    is_new, why = release.changed_since_published(changed, ver(changed), published, spelling, fetch, "x")
    assert is_new and ("__init__.py" in why or "index.js" in why), why
    assert release.changed_since_published(new, ver(new), [], spelling, fetch, "x")[0] is True


def test_the_manifest_declares_the_interface_browser_INTERFACE_names():
    interface = release.browser_interface()
    assert release.manifest("v1", "d", "0" * 40)["interface"] == interface


def test_the_installed_driver_accepts_the_interface_this_tree_builds():
    """A browser whose interface the driver CI tests with refuses is untestable (#835)."""
    version = pytest.importorskip("camoucat.__version__")
    c = version.CONSTRAINTS
    assert c.MIN_INTERFACE <= release.browser_interface() <= c.INTERFACE


def test_this_fork_releases_by_tag_and_publishes_to_no_registry():
    """coffeegrind123/camoufox-free ships one browser zip per tag (build.yml).

    Upstream's release.yml cuts on a schedule and publishes to PyPI and npm;
    merged in from upstream it would run here. Keep it out.
    """
    workflows = release.REPO_ROOT / ".github" / "workflows"
    assert not (workflows / "release.yml").exists()
    build = yaml.safe_load((workflows / "build.yml").read_text(encoding="utf-8"))
    matrix = build["jobs"]["build"]["strategy"]["matrix"]
    assert (matrix["target"], matrix["arch"]) == (["linux"], ["x86_64"])
    assert build["jobs"]["build"]["needs"] == ["verify", "ubo"]
    text = (workflows / "build.yml").read_text(encoding="utf-8")
    assert "python3 -m ci.release check-release" in text
    # `make dir` (ci.run_prepare) fetches stock's PGO profile for the pinned
    # Firefox and refuses a pin for another one (browser/scripts/pgo.py).
    assert "python3 -m ci.run_prepare" in text


def test_tested_reads_the_gate_on_the_commit(monkeypatch):
    checks = {"check_runs": [{"name": "All tests passed", "conclusion": "success"}]}
    monkeypatch.setattr(release, "http_json", lambda url, **_: checks)
    assert release.gate_passed("a" * 40)
    checks["check_runs"][0]["conclusion"] = "failure"
    assert not release.gate_passed("a" * 40)


def _alias(tmp_path, stamp=None):
    src = tmp_path / "camoucat"
    for rel in ("pyproject.toml", "README.md"):
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(release.REPO_ROOT / rel, src / rel)
    for d in ("camoucat", release.PIN_PACKAGE, release.NPM_DIR):
        shutil.copytree(release.REPO_ROOT / d, src / d, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
    if stamp:
        release.stamp_checkout(*stamp, "daijro/camoufox", src)
    out = tmp_path / "camoufox"
    written = release.alias_wrapper("camoufox", out, src)
    return src, out, written


def test_the_camoufox_wrapper_is_the_camoucat_wrapper_under_its_old_name(tmp_path):
    src, out, written = _alias(tmp_path, ("v156.0.1-beta.33", "0.5.8b2", "0.5.8-beta.2"))
    # No pin: an old name's wrapper depends on camoucat's, which has it.
    assert sorted(p.relative_to(out).as_posix() for p in written) == [
        "README.md", "camoufox/LICENSE", "camoufox/__init__.py", "camoufox/__main__.py",
        "npm/LICENSE", "npm/README.md", "npm/cli.js", "npm/index.d.ts",
        "npm/index.js", "npm/package.json", "pyproject.toml",
    ]
    # camoucore's wrapper-init.py names no package, so it is the same file.
    assert (out / "camoufox/__init__.py").read_bytes() == (src / "camoucat/__init__.py").read_bytes()
    # What camoucore's check_no_driver holds a wrapper's __main__.py to, for camoufox.
    assert (out / "camoufox/__main__.py").read_text() == check_no_driver.MAIN.replace("camoucat", "camoufox")
    assert 'import "camoucore/camoufox/cli.js";' in (out / "npm/cli.js").read_text()
    assert 'export * from "camoucore/camoufox";' in (out / "npm/index.js").read_text()
    for rel in ("README.md", "npm/README.md", "camoucat/LICENSE"):
        assert (out / rel.replace("camoucat/", "camoufox/")).read_bytes() == (src / rel).read_bytes(), rel

    pyproject = (out / "pyproject.toml").read_text()
    assert re.search(r'^name = "camoufox"$', pyproject, re.M)
    assert re.search(r'^version = "0.5.8b2"$', pyproject, re.M)
    assert 'camoufox = "camoucore.camoufox.__main__:cli"' in pyproject
    # camoucat at exactly this version, with each extra, in place of camoucore.
    requirement = r'"(camou\w+)((?:\[[^\]]*\])?)==([^"]*)"'
    assert re.findall(requirement, pyproject) == [
        ("camoucat", extra, "0.5.8b2")
        # Each camoucore requirement, pinned by version or (this fork) by git URL.
        for extra in re.findall(r'"camoucore((?:\[[^\]]*\])?)(?:==| @ )', (src / "pyproject.toml").read_text())]
    assert '"camoufox_pin' not in pyproject
    pkg = json.loads((out / "npm/package.json").read_text())
    theirs = json.loads((src / "npm/package.json").read_text())
    assert (pkg["name"], pkg["version"], pkg["bin"]) == ("camoufox", "0.5.8-beta.2", {"camoufox": "cli.js"})
    assert pkg["dependencies"] == {"camoucat": "0.5.8-beta.2"}
    assert pkg["peerDependencies"] == theirs["peerDependencies"]
    assert not [k for k in [*pkg["exports"], *pkg["files"]] if "_pin" in k]
    # The repository and the website keep their names.
    assert pkg["repository"] == theirs["repository"] and pkg["homepage"] == theirs["homepage"]
    assert 'Repository = "https://github.com/coffeegrind123/camoufox-free"' in pyproject
    for f in written:
        if f.name not in release.VERBATIM:
            text = re.sub(r"https?://\S+", "", f.read_text())
            names = set(re.findall(r"\bcamoucat", text))
            assert not names or f.name in ("pyproject.toml", "package.json"), f"{f.relative_to(out)} names camoucat"


def test_alias_is_written_into_a_fresh_directory(tmp_path):
    (tmp_path / "stale.txt").write_text("x")
    with pytest.raises(SystemExit):
        release.cmd_alias(argparse.Namespace(name="camoufox", out=str(tmp_path)))


def test_a_version_any_wrapper_name_has_is_never_reused(monkeypatch):
    registries = {
        "https://pypi.org/pypi/camoucat/json": {"releases": {"0.5.8b1": []}},
        "https://registry.npmjs.org/camoucat": {"versions": {"0.5.8-beta.1": {}}},
        "https://pypi.org/pypi/camoufox/json": {"releases": {"0.5.7": [], "0.5.8b2": []}},
        "https://registry.npmjs.org/camoufox": {"versions": {"0.5.7": {}}},
    }
    monkeypatch.setattr(release, "http_json", lambda url, **_: registries[url])
    pypi, npm = release.registry_versions(("camoucat", *release.ALIASES))
    assert plan_prerelease("0.5.8", pypi, npm).py == "0.5.8b3"
    assert release.registry_versions() == (["0.5.8b1"], ["0.5.8-beta.1"])


def test_the_old_name_depends_on_camoucat_alone_when_the_wrapper_pins_camoucore_by_git(tmp_path):
    """This fork pins camoucore by git URL, not by version; the old name's
    wrapper must still depend on camoucat at its own version and nothing else,
    as camoucore's check_wrapper requires of an old name."""
    _, out, _ = _alias(tmp_path)
    pyproject = (out / "pyproject.toml").read_text()
    deps = tomllib.loads(pyproject)["project"]
    version = deps["version"]
    assert "git+" not in pyproject and "camoucore" not in str(deps.get("dependencies"))
    assert deps["dependencies"] == [f"camoucat=={version}"]
    assert deps["optional-dependencies"]["geoip"] == [f"camoucat[geoip]=={version}"]
