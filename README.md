# ha-lts-image

Unofficial personal LTS-style Home Assistant image: a pinned official release plus tracked library bumps.
Not affiliated with or endorsed by the Open Home Foundation. Provided as is, with no support.

Scaffolding for a stable Home Assistant image: one official release (the base) plus the library
bumps for the integrations we run, taken from later official releases.

## Files

| File | Purpose |
|---|---|
| `watchlist.txt` | Integration domains to watch, one per line. Starts with `unifi`. |
| `BASE_TAG` | The official release the image is based on (first line), for example `2026.10.4`. |
| `scripts/lts_bumps.py` | Finds the bump-only changes between the base and a later tag and, with `--apply`, cherry-picks them. |
| `.github/workflows/lts-watch.yml` | Weekly report against the newest stable tag. Also runs the tests. Changes nothing. |
| `.github/workflows/apply-bumps.yml` | Manual. Applies the bumps to a branch of the fork, runs the gates in the official image, opens a pull request on its LTS branch and merges it only when `auto_merge` is on and the gates passed. Dry run and no merge by default. Needs the `FORK_TOKEN` secret. |
| `backports.txt`, `backports/` | Curated upstream PR numbers taken whatever they touch (applied after the bumps). A `backports/<PR>.patch` is a hand-adapted version used when the upstream commit does not apply cleanly to our base; the commit keeps the "(#PR)" subject so it is skipped once the base contains it. |
| `.github/workflows/release.yml` | The whole chain in one button: Apply bumps (real, auto-merge) then Build image with the label taken from the newest release the bumps came from. Stops red when the gates fail or the pull request stays open. Inputs: `target`, `push` (default on), `dry_run`, `build_if_nothing_new`. The two workflows it calls can still be run on their own. |
| `scripts/sync_issues.py`, `.github/ISSUE_TEMPLATE/` | Mirrors the watch report into issues: one per manual item (library bumps that need code, backports not in the target), with the bumps waiting behind it as a checklist; bumps applied automatically get none. Closed as `applied` once the fork's LTS branch contains the upstream PR. Issues without the hidden `lts:pr` marker (held items, contributor requests) are never touched. The watch runs it as a dry run by default; `sync` creates and changes issues, and the repository variable `LTS_ISSUES=on` turns it on for the weekly run. |
| `scripts/apply_bumps.sh` | Step 1 of that workflow: prepares the branch locally, pushes nothing. |
| `scripts/check_bumps.sh`, `scripts/walk_imports.py` | Step 2, the gates: the libraries install together under the base release's constraints, `pip check` is clean, and no watched integration module newly fails to import. Needs docker. |
| `Dockerfile`, `scripts/image_inputs.sh`, `scripts/check_image.sh`, `.github/workflows/build-image.yml` | The image: the official base plus the fork's changed `homeassistant/` files and library pins. The workflow builds linux/amd64, runs the image checks (imports, installed versions, orjson shim, start with an empty config) and pushes to Docker Hub only when `push` is on. `fork_branch` builds and checks another branch of the fork instead of the LTS branch (a test of a feature backport pull request before it is merged); it cannot be combined with `push`. Tags: `<base>-LTS-<label>` an immutable `-r<run>` copy, and `<base>-LTS-latest` (moves with every push, never past the base). |
| `scripts/publish_bumps.sh` | Step 3: push, pull request, optional rebase-merge (keeps one commit per upstream PR, which the next run relies on). |
| `tests/` | Tests on a small synthetic repository. |

## Layers

From the safest to the riskiest, each layer sits on the one before:

1. **Base**: the official release image, unchanged.
2. **Library bumps**: bump-only upstream changes of the watched integrations, so integrations keep working with their third-party services. Applied by Apply bumps, gated.
3. **Security patches**: just enough to mitigate a vulnerability (`backports.txt`, with an adapted patch in `backports/` where needed).
4. **Feature backports**: nice to have, the highest risk of breaking the image. A pull request on the fork's LTS branch, reviewed and merged by hand, only for changes already in a tagged upstream release. Every code file is checked against the base before it goes in, because a clean merge does not mean the code has what it needs from the base.

## How a change is sorted

Every upstream PR between the base and the target tag that changes a watched integration's
`manifest.json` is sorted into one of:

- **apply**: the PR changes only the manifest, `requirements_all.txt`, `requirements_test_all.txt` and
  tests of watched integrations.
- **manual**: the PR also changes other files (integration code, other integrations' manifests, shared files).
- **blocked**: an earlier PR for the same library needed manual work, so later bumps wait. They may rely on that
  code change. Take a library's bumps in order and stop at the first one that needs code.
- **ignored** (JSON only): a manifest change that is not a library version change.

PRs already in the base are left out. Only stable release tags count as targets, never betas.

## Run it locally

```
git clone --filter=blob:none --no-checkout --depth=1 --branch 2026.10.4 https://github.com/home-assistant/core upstream
git -C upstream fetch --filter=blob:none --shallow-since=2026-08-01 origin refs/tags/2026.12.2:refs/tags/2026.12.2
python scripts/lts_bumps.py --repo upstream --base 2026.10.4 --target 2026.12.2 --out report
```

`--apply` cherry-picks the "apply" PRs, oldest first, onto the current branch of `--repo`. The branch must be
cut from the base tag. A conflict aborts that pick and blocks later bumps of the same library.

## What is not here yet

- A dependency check: that the bumped libraries still install together under the base's constraints.
- A test that the watched integrations still load.
- A second watch list for core packages (security fixes such as orjson).
- Building the image.

## License

The tooling in this repository (scripts, workflows, notes) is licensed under the Apache License 2.0, see
`LICENSE`. Copyright 2026 William Mandra.

Home Assistant itself is also Apache 2.0, and the packages in any image built from it keep their own licenses.
This license covers only what is in this repository.

## Patch notes

When Build image runs with `push` on, it also creates a GitHub Release named after the pushed tag (`<tag>-r<run>`) whose
notes list the base version, the digest, the commits the fork carries on top of the base (with links to the upstream
pull requests) and the installed library pins (`scripts/release_notes.sh`). The "LTS patch notes" entry on Home
Assistant's About page links to the Releases page. Needs the workflow permission `contents: write`.
