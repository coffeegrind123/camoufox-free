# Contributing to Camoucat

Thanks for your interest in contributing.

| Contribution | How |
|---|---|
| Bug report | Open a pull request with steps to reproduce, expected behaviour and actual behaviour. |
| Detection report | Open a pull request with the affected build, a minimal reproduction and the observed result. |
| Feature request | Open a pull request describing the use case. |
| Code or docs | Fork, branch, and open a pull request; its body is the tracking record. |

GitHub issues are disabled in this fork. Keep the reproduction and rationale in
the pull request body.

## Setup

The browser builds on Linux; the steps are in the
[upstream README](https://github.com/daijro/camoufox#building-the-browser). Install [ccache](https://ccache.dev/)
(`sudo apt install ccache` or `sudo dnf install ccache`). The build config
enables it, so a rebuild after a small change takes about 5 minutes instead of
40.

### What goes where

| Change | Repository |
|---|---|
| The launchers, Python and TypeScript: launch options, fingerprint generation and its data files, geoip, `camoucat fetch` and the rest of the CLI | [coffeegrind123/camoucore](https://github.com/coffeegrind123/camoucore), where they ship in the one `camoucore` package as `camoucore.camoucat` (npm: `camoucore/camoucat`). Code, tests and issues go there ([Python](https://github.com/coffeegrind123/camoucore/blob/main/python/camoucat/docs/README.md#development), [TypeScript](https://github.com/coffeegrind123/camoucore/blob/main/typescript/camoucat/docs/README.md#development)). |
| The browser: patches, settings, fonts, the build, its tests and CI | Here. |
| The `camoucat` release wrapper ([`packages/camoucat/`](packages/camoucat)): camoucore's launcher under the `camoucat` name, an exact `camoucore` pin and the browser pin | Here, but it holds no launcher code: one alias `__init__.py` and version pins. |

A change that needs both is a pair of pull requests that test against each
other; the browser lands and ships first, then the launcher
([`ci/README.md`](ci/README.md#a-paired-change)). The static CI job fails a pull
request here that adds launcher code (`python/`, `typescript/`, a module in
`packages/camoucat/pypi/camoucat/` other than `__init__.py` and `__main__.py`, or Python or TypeScript
outside `browser/`, `ci/`, `.github/` and `packages/camoufox/`); open it against camoucore
instead.

## Pull request rules

The engineering rules in [`AGENTS.md`](AGENTS.md) apply to every change,
whether a person or an agent wrote it: less code, no band-aids, no flakes, and
docs that ship with the code.

1. Each pull request is self-contained: reproduction, rationale and verification.
2. Follow the pull request template.
3. Keep commits focused: one logical change per commit.
4. Describe what you changed and why.
5. The test pipeline must pass.

## Testing

**CI runs everything on every pull request.**
[`.github/workflows/tests.yml`](.github/workflows/tests.yml) builds the browser
from your branch when you touch browser sources (and tests the published
release when you do not), then runs every suite. The aggregate check is
**`All tests passed`**, and branch protection requires it before merging. CI
leaves a summary comment on the pull request, so there is nothing to attach by
hand.

The stealth check needs a credential, and GitHub gives secrets only to pull
requests whose branch is in this repository. If you have write access, push your
branch here rather than to a fork; on a fork pull request that check is skipped
and the summary says so.

While you work, run the suite that covers your change:

| You changed | Run | Docs |
|---|---|---|
| Which suite for which change | the table in `AGENTS.md` | [`AGENTS.md`](AGENTS.md#testing) |
| Any CI job, locally | `python3 -m ci.<runner>` | [`ci/README.md`](ci/README.md#running-a-piece-by-hand) |
| Browser patches, C++, Juggler | build-tester: the raw binary, no launcher | [`browser/tests/build-tester/README.md`](browser/tests/build-tester/README.md) |
| Proxy handling | service tests: the installed driver with real proxies | [`browser/tests/service/README.md`](browser/tests/service/README.md) |

build-tester and the service tests check different layers, and passing one
does not stand in for the other. How they differ:
[build-tester README](browser/tests/build-tester/README.md#how-it-differs-from-the-service-tests).

## Reporting issues

Search existing issues first. A launcher problem (options, identities, install,
`camoucat fetch`) belongs in [camoucore's issues](https://github.com/coffeegrind123/camoucore/issues);
a browser one (a patch, a detection, a crash) here. Include:

- Camoucat package and browser version (`camoucat version`)
- OS, and your Python or Node.js version
- A minimal reproducible example
