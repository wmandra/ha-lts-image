#!/usr/bin/env python3
"""Find library-bump-only upstream changes for a watch list of Home Assistant integrations.

Reads an upstream core checkout (a blobless, shallow clone is enough), looks at every PR between a
base tag and a target tag, and sorts the PRs that touch a watched integration's manifest into:

  apply    the PR only changes the manifest, the requirements files and tests of watched integrations
  manual   the PR also changes other files (integration code, shared files, other manifests)
  ignored  (JSON only) the manifest change is not a library version change
  blocked  an earlier PR for the same library needed manual work, so later bumps are held back
           (they may depend on that code change)

Curated backports (backports.txt, upstream PR numbers) are applied after the bumps whatever they touch.

With --apply it cherry-picks the "apply" PRs, oldest first, onto the current branch.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import OrderedDict
from pathlib import Path

STABLE_TAG = re.compile(r"^(\d{4})\.(\d{1,2})\.(\d+)$")
PR_NUMBER = re.compile(r"\(#(\d+)\)\s*$")
MANIFEST = re.compile(r"^homeassistant/components/([^/]+)/manifest\.json$")
TESTS = re.compile(r"^tests/components/([^/]+)/")
REQUIREMENT = re.compile(r"""["']([A-Za-z0-9_.\-]+)(?:\[[^\]]*\])?==([^"',\s]+)""")
REQUIREMENTS_FILES = {"requirements_all.txt", "requirements_test_all.txt"}


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=check)


def read_watchlist(path: Path) -> list[str]:
    lines = (line.split("#", 1)[0].strip() for line in path.read_text().splitlines())
    return [line for line in lines if line]


def read_backports(path: Path) -> list[str]:
    """Upstream PR numbers to take whatever they touch, one per line; '#' starts a comment."""
    if not path.exists():
        return []
    numbers = []
    for line in path.read_text().splitlines():
        token = line.split("#", 1)[0].strip()
        if token:
            numbers.append(token)
    return numbers


def latest_stable_tag(repo: Path) -> str:
    tags = [t for t in git(repo, "tag", "--list").stdout.split() if STABLE_TAG.match(t)]
    if not tags:
        raise SystemExit("no stable release tag found in the upstream checkout")
    return max(tags, key=lambda t: tuple(int(x) for x in STABLE_TAG.match(t).groups()))


def pr_numbers_in(repo: Path, rev: str) -> set[str]:
    subjects = git(repo, "log", "--format=%s", rev).stdout.splitlines()
    return {m.group(1) for s in subjects if (m := PR_NUMBER.search(s))}


def commits_between(repo: Path, base: str, target: str, applied_ref: str | None = None) -> list[dict]:
    """One entry per PR between base and target, oldest first, PRs already in applied_ref (default: base) left out."""
    out = git(repo, "log", "--reverse", "--no-merges", "--name-only", "--format=@@%H\t%s", f"{base}..{target}").stdout
    commits, current = [], None
    for line in out.splitlines():
        if line.startswith("@@"):
            sha, subject = line[2:].split("\t", 1)
            current = {"sha": sha, "subject": subject, "files": []}
            commits.append(current)
        elif line.strip() and current is not None:
            current["files"].append(line.strip())
    in_base = pr_numbers_in(repo, applied_ref or base)
    seen: OrderedDict[str, dict] = OrderedDict()
    for c in commits:
        m = PR_NUMBER.search(c["subject"])
        c["pr"] = m.group(1) if m else None
        key = c["pr"] or c["sha"]
        if c["pr"] in in_base or key in seen:
            continue
        seen[key] = c
    return list(seen.values())


def library_changes(repo: Path, sha: str, manifests: list[str]) -> list[dict]:
    """Library version changes in the manifest diff of one commit: [{name, old, new}]."""
    diff = git(repo, "show", "-U0", "--format=", sha, "--", *manifests).stdout
    old: dict[str, str] = {}
    new: dict[str, str] = {}
    for line in diff.splitlines():
        if line.startswith(("+++", "---")) or not line or line[0] not in "+-":
            continue
        for name, version in REQUIREMENT.findall(line):
            (new if line[0] == "+" else old)[name.lower().replace("_", "-")] = version
    return [{"name": n, "old": old.get(n), "new": v} for n, v in new.items() if old.get(n) != v]


def classify(commit: dict, watch: set[str]) -> dict | None:
    """Return None when the commit does not touch a watched manifest."""
    manifests = [f for f in commit["files"] if MANIFEST.match(f)]
    domains = {MANIFEST.match(f).group(1) for f in manifests}
    if not domains & watch:
        return None
    unwatched = sorted(domains - watch)
    extra = []
    for f in commit["files"]:
        if f in manifests or f in REQUIREMENTS_FILES:
            continue
        tests = TESTS.match(f)
        if tests and tests.group(1) in watch:
            continue
        extra.append(f)
    kind = "shared" if unwatched else "code" if extra else "pure"
    return {"domains": sorted(domains & watch), "unwatched_domains": unwatched, "extra_files": extra, "kind": kind,
            "manifests": manifests}


def plan(repo: Path, base: str, target: str, watch: list[str], applied_ref: str | None = None) -> list[dict]:
    entries, blocked = [], {}
    for c in commits_between(repo, base, target, applied_ref):
        info = classify(c, set(watch))
        if info is None:
            continue
        libs = library_changes(repo, c["sha"], info["manifests"])
        names = [lib["name"] for lib in libs]
        held = [n for n in names if n in blocked]
        if not libs:
            status, reason = "ignored", "no library version change (manifest metadata only)"
        elif held:
            status, reason = "blocked", f"an earlier change to {held[0]} needs manual work (#{blocked[held[0]]})"
        elif info["kind"] == "pure":
            status, reason = "apply", ""
        else:
            status = "manual"
            reason = ("also touches other integrations' manifests: " + ", ".join(info["unwatched_domains"])
                      if info["kind"] == "shared" else "also changes: " + ", ".join(info["extra_files"][:4]))
        if status == "manual":
            for n in names:
                blocked.setdefault(n, c["pr"] or c["sha"][:9])
        entries.append({"pr": c["pr"], "sha": c["sha"], "subject": c["subject"], "domains": info["domains"],
                        "libraries": libs, "kind": info["kind"], "status": status, "reason": reason})
    return entries


PIN = re.compile(r"^\+([A-Za-z0-9_.\-]+)==([^\s;#]+)")
PIN_FILES = ("requirements.txt", "requirements_all.txt")


def plan_backports(repo: Path, base: str, target: str, numbers: list[str], applied_ref: str | None = None,
                   patch_dir: Path | None = None) -> list[dict]:
    """Entries for the curated PRs: apply when they are in base..target and not yet on the branch.

    PRs already on the branch (or in the base) are left out. A PR that is not in the target tag yet needs
    manual work (it may be merged upstream but not released). When patch_dir/<PR>.patch exists it is a hand-adapted
    version for our base (the upstream commit does not apply cleanly) and is used instead of the cherry-pick.
    """
    if not numbers:
        return []
    present = pr_numbers_in(repo, applied_ref or base)
    found = {c["pr"]: c for c in commits_between(repo, base, target, applied_ref) if c["pr"]}
    entries = []
    for n in numbers:
        if n in present:
            continue
        c = found.get(n)
        patch = patch_dir / f"{n}.patch" if patch_dir else None
        patch = patch if patch and patch.exists() else None
        if c is None and patch is not None:
            # Merged upstream but not in the target release yet: a hand-adapted patch is self-contained, so it can
            # go in now. The subject keeps "(#PR)" so the PR counts as present once the base or branch has it.
            first = (patch.read_text().splitlines() or [""])[0]
            title = first.lstrip("# ").strip() if first.startswith("#") else ""
            subject = title if title.endswith(f"(#{n})") else f"{title or 'Backport of upstream PR'} (#{n})"
            entries.append({"pr": n, "sha": None, "subject": subject, "domains": [], "libraries": [], "pins": [],
                            "kind": "backport", "status": "apply", "patch": str(patch),
                            "reason": f"curated backport (adapted patch, not in {target} yet)"})
            continue
        if c is None:
            entries.append({"pr": n, "sha": None, "subject": f"(#{n})", "domains": [], "libraries": [], "pins": [],
                            "kind": "backport", "status": "manual", "reason": f"not in {target}"})
            continue
        diff = git(repo, "show", "-U0", "--format=", c["sha"], "--", *PIN_FILES).stdout
        pins = sorted({f"{m.group(1)}=={m.group(2)}" for m in map(PIN.match, diff.splitlines()) if m})
        entries.append({"pr": n, "sha": c["sha"], "subject": c["subject"], "domains": [], "libraries": [],
                        "pins": pins, "kind": "backport", "status": "apply", "patch": str(patch) if patch else None,
                        "reason": "curated backport" + (" (adapted patch)" if patch else "")})
    return entries


def net_effect(entries: list[dict]) -> dict[str, dict]:
    """Per library: the version we start from and the version the 'apply' bumps reach."""
    result: dict[str, dict] = {}
    for e in entries:
        if e["status"] != "apply":
            continue
        for lib in e["libraries"]:
            r = result.setdefault(lib["name"], {"from": lib["old"], "to": lib["new"], "count": 0})
            r["to"] = lib["new"]
            r["count"] += 1
    return result


def write_lists(out: Path, entries: list[dict]) -> None:
    """libs.txt: the library versions the bumps reach (for pip); domains.txt: the integrations they touch."""
    out.mkdir(parents=True, exist_ok=True)
    libs = [f"{name}=={v['to']}" for name, v in sorted(net_effect(entries).items())]
    libs += sorted({pin for e in entries if e["status"] == "apply" for pin in e.get("pins", [])})
    domains = sorted({d for e in entries if e["status"] == "apply" for d in e["domains"]})
    (out / "libs.txt").write_text("".join(f"{line}\n" for line in libs))
    (out / "domains.txt").write_text("".join(f"{d}\n" for d in domains))


def markdown(base: str, target: str, watch: list[str], entries: list[dict]) -> str:
    entries = [e for e in entries if e["status"] != "ignored"]
    counts = {s: sum(1 for e in entries if e["status"] == s) for s in ("apply", "manual", "blocked")}
    backports = sum(1 for e in entries if e.get("kind") == "backport" and e["status"] == "apply")
    lines = [f"# Library bumps: {base} to {target}", "",
             f"Watched integrations: {', '.join(watch)}", "",
             f"{counts['apply']} to apply ({backports} of them curated backports), {counts['manual']} need manual work, {counts['blocked']} blocked.", ""]
    net = net_effect(entries)
    if net:
        lines += ["## Net effect of the bumps to apply", ""]
        lines += [f"- {n}: {v['from']} to {v['to']} ({v['count']} bumps)" for n, v in sorted(net.items())]
        lines.append("")
    for status, title in (("manual", "Need manual work"), ("blocked", "Blocked by an earlier manual change"),
                          ("apply", "To apply, oldest first")):
        rows = [e for e in entries if e["status"] == status]
        if not rows:
            continue
        lines += [f"## {title}", ""]
        for e in rows:
            libs = ", ".join(f"{lib['name']} {lib['old']} to {lib['new']}" for lib in e["libraries"])
            if e.get("kind") == "backport":
                libs = "backport" + (": " + ", ".join(e["pins"]) if e.get("pins") else "")
            libs = libs or "no version change"
            extra = f" ({e['reason']})" if e["reason"] else ""
            title = PR_NUMBER.sub("", e["subject"]).strip()
            lines.append(f"- #{e['pr']} {title}: {libs}{extra}")
        lines.append("")
    return "\n".join(lines)


def apply(repo: Path, base: str, entries: list[dict]) -> None:
    if git(repo, "merge-base", "--is-ancestor", base, "HEAD", check=False).returncode != 0:
        raise SystemExit(f"HEAD is not based on {base}; check out a branch cut from that tag first")
    for e in entries:
        if e["status"] != "apply":
            continue
        if e.get("patch"):
            r = git(repo, "apply", "--index", e["patch"], check=False)
            if r.returncode == 0:
                git(repo, "commit", "-q", "-m", f"{e['subject']}\n\nAdapted backport of upstream PR #{e['pr']}"
                               + (f", commit {e['sha']}." if e["sha"] else " (not in a release yet)."))
                e["applied"] = "ok"
                continue
            git(repo, "reset", "-q", "--hard", "HEAD", check=False)
            e["applied"], e["status"], e["reason"] = "conflict", "manual", "adapted patch no longer applies"
            continue
        r = git(repo, "cherry-pick", "-x", e["sha"], check=False)
        if r.returncode == 0:
            e["applied"] = "ok"
            continue
        if not git(repo, "status", "--porcelain").stdout.strip() and (repo / ".git" / "CHERRY_PICK_HEAD").exists():
            git(repo, "cherry-pick", "--skip")
            e["applied"] = "already present"
            continue
        git(repo, "cherry-pick", "--abort", check=False)
        e["applied"] = "conflict"
        e["status"], e["reason"] = "manual", "cherry-pick conflict"
        for lib in e["libraries"]:  # hold back later bumps of the same library
            for later in entries[entries.index(e) + 1:]:
                if later["status"] == "apply" and any(x["name"] == lib["name"] for x in later["libraries"]):
                    later["status"], later["reason"] = "blocked", f"conflict on #{e['pr']}"


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo", required=True, type=Path, help="upstream core checkout")
    p.add_argument("--base", help="base tag; default: the first line of BASE_TAG")
    p.add_argument("--target", default="latest", help="target tag or 'latest' (newest stable tag)")
    p.add_argument("--watchlist", type=Path, default=Path("watchlist.txt"))
    p.add_argument("--backports", type=Path, default=Path("backports.txt"), help="curated upstream PR numbers")
    p.add_argument("--base-tag-file", type=Path, default=Path("BASE_TAG"))
    p.add_argument("--out", type=Path, help="directory for report.json and report.md")
    p.add_argument("--applied-ref", help="skip PRs already present in this ref (default: the base tag); use HEAD on the LTS branch")
    p.add_argument("--apply", action="store_true", help="cherry-pick the 'apply' PRs onto the current branch")
    a = p.parse_args()
    base = a.base or a.base_tag_file.read_text().split()[0]
    target = latest_stable_tag(a.repo) if a.target == "latest" else a.target
    watch = read_watchlist(a.watchlist)
    entries = plan(a.repo, base, target, watch, a.applied_ref)
    entries += plan_backports(a.repo, base, target, read_backports(a.backports), a.applied_ref,
                             a.backports.parent / "backports")
    if a.apply:
        apply(a.repo, base, entries)
    report = markdown(base, target, watch, entries)
    print(report)
    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)
        (a.out / "report.md").write_text(report + "\n")
        (a.out / "report.json").write_text(json.dumps(
            {"base": base, "target": target, "watch": watch, "entries": entries}, indent=2) + "\n")
        write_lists(a.out, entries)


if __name__ == "__main__":
    sys.exit(main())
