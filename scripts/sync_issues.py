#!/usr/bin/env python3
"""Mirror the watch report into GitHub issues of this repository.

One issue per item that needs a human: every "manual" entry of the report (library bumps that need code, curated
backports that are not in the target yet). Bumps that are blocked behind a manual one are listed as a checklist in the
blocker's issue, and bumps the tooling applies by itself get no issue. An issue is found again by the hidden marker
"<!-- lts:pr=N -->" in its body; issues without a marker (held items, requests, anything written by hand) are never
touched, except that a marked one is closed as "applied" once upstream PR N is in the fork's LTS branch (or the base).

Needs the gh CLI and GH_TOKEN with issues: write. --dry-run prints what would happen and changes nothing.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import lts_bumps  # noqa: E402

MARKER = re.compile(r"<!-- lts:pr=(\d+) -->")
UPSTREAM = "home-assistant/core"
LABELS = {
    "bump": ("0e8a16", "Library bump of a watched integration"),
    "backport": ("1d76db", "Curated backport (security or feature)"),
    "manual": ("d93f0b", "Needs manual work before it can go in"),
    "held": ("fbca04", "Deliberately on hold"),
    "applied": ("5319e7", "Now in the fork's LTS branch"),
    "request": ("c5def5", "Request from a contributor"),
}


def link(pr: str) -> str:
    return f"{UPSTREAM}#{pr}"


def blocker_of(entry: dict) -> str | None:
    m = re.search(r"\(#(\d+)\)", entry.get("reason", "")) if entry["status"] == "blocked" else None
    return m.group(1) if m else None


def desired_issues(entries: list[dict], base: str, target: str) -> dict[str, dict]:
    """{pr: {title, body, labels}} for every manual entry, with the bumps waiting behind it."""
    waiting: dict[str, list[dict]] = {}
    for e in entries:
        b = blocker_of(e)
        if b:
            waiting.setdefault(b, []).append(e)
    out = {}
    for e in entries:
        if e["status"] != "manual" or not e["pr"]:
            continue
        backport = e.get("kind") == "backport"
        title = lts_bumps.PR_NUMBER.sub("", e["subject"]).strip()
        title = f"{title} ({link(e['pr'])})" if title and title != f"(#{e['pr']})" else f"Backport {link(e['pr'])}"
        lines = [f"<!-- lts:pr={e['pr']} -->", f"Upstream: https://github.com/{UPSTREAM}/pull/{e['pr']}", ""]
        lines.append(f"- Layer: {'backport' if backport else 'library bump'}")
        if e["domains"]:
            lines.append(f"- Integration: {', '.join(e['domains'])}")
        for lib in e["libraries"]:
            lines.append(f"- Library: {lib['name']} {lib['old']} to {lib['new']}")
        if e.get("pins"):
            lines.append(f"- Pins: {', '.join(e['pins'])}")
        lines.append(f"- Why manual: {e['reason']}")
        lines += ["", f"Last seen by the watch against {target} (base {base}). Kept in step by the workflow; "
                      "put notes in comments, the description is rewritten."]
        if waiting.get(e["pr"]):
            lines += ["", "### Waiting behind this", ""]
            lines += [f"- [ ] {link(w['pr'])} {lts_bumps.PR_NUMBER.sub('', w['subject']).strip()}" for w in waiting[e["pr"]]]
        out[e["pr"]] = {"title": title, "body": "\n".join(lines) + "\n",
                        "labels": ["manual", "backport" if backport else "bump"]}
    return out


def decide(existing: dict[str, dict], desired: dict[str, dict], present: set[str] | None) -> list[tuple]:
    """Actions: ('create', pr, want), ('update', pr, want, issue), ('reopen', pr, want, issue), ('close', pr, issue).

    existing: marked issues by upstream PR ({number, state, title, body, labels}); present: PR numbers the LTS branch
    (or the base) already contains, None when unknown (then nothing is closed).
    """
    actions = []
    for pr, want in desired.items():
        have = existing.get(pr)
        if have is None:
            actions.append(("create", pr, want))
        elif have["state"] == "closed":
            if "applied" not in have["labels"]:  # a human closed it: leave it alone
                continue
            actions.append(("reopen", pr, want, have))
        elif have["title"] != want["title"] or have["body"] != want["body"]:
            actions.append(("update", pr, want, have))
    for pr, have in existing.items():
        if have["state"] == "open" and pr not in desired and present is not None and pr in present:
            actions.append(("close", pr, have))
    return actions


def gh(*args: str, stdin: str | None = None) -> str:
    r = subprocess.run(["gh", *args], capture_output=True, text=True, input=stdin)
    if r.returncode:
        raise RuntimeError(f"gh {' '.join(args[:3])}: {r.stderr.strip()}")
    return r.stdout


def load_existing(repo: str) -> dict[str, dict]:
    out = gh("api", "--paginate", f"repos/{repo}/issues?state=all&per_page=100", "--jq", ".[] | select(.pull_request|not)")
    existing = {}
    for line in out.splitlines():
        i = json.loads(line)
        m = MARKER.search(i.get("body") or "")
        if m:
            existing[m.group(1)] = {"number": i["number"], "state": i["state"], "title": i["title"],
                                    "body": i["body"], "labels": [lb["name"] for lb in i["labels"]]}
    return existing


def ensure_labels(repo: str) -> None:
    for name, (color, desc) in LABELS.items():
        r = subprocess.run(["gh", "api", f"repos/{repo}/labels", "-f", f"name={name}", "-f", f"color={color}",
                            "-f", f"description={desc}"], capture_output=True, text=True)
        if r.returncode and "already_exists" not in r.stdout + r.stderr:
            raise RuntimeError(f"label {name}: {r.stderr.strip() or r.stdout.strip()}")


def patch(repo: str, number: int, **fields) -> None:
    gh("api", "-X", "PATCH", f"repos/{repo}/issues/{number}", "--input", "-", stdin=json.dumps(fields))


def run(repo: str, actions: list[tuple], target: str, dry: bool) -> None:
    for a in actions:
        kind, pr = a[0], a[1]
        what = {"create": "create", "update": "update", "reopen": "reopen", "close": "close as applied"}[kind]
        print(f"{what}: {link(pr)}" + (f" -> #{a[3]['number']}" if kind in ("update", "reopen") else
                                          f" -> #{a[2]['number']}" if kind == "close" else ""))
        if dry:
            continue
        if kind == "create":
            gh("api", f"repos/{repo}/issues", "--input", "-",
               stdin=json.dumps({"title": a[2]["title"], "body": a[2]["body"], "labels": a[2]["labels"]}))
        elif kind in ("update", "reopen"):
            labels = sorted((set(a[3]["labels"]) - {"applied"}) | set(a[2]["labels"]))
            patch(repo, a[3]["number"], title=a[2]["title"], body=a[2]["body"], labels=labels,
                  **({"state": "open"} if kind == "reopen" else {}))
        else:
            n = a[2]["number"]
            gh("api", f"repos/{repo}/issues/{n}/comments", "-f",
               f"body=Now in the fork's LTS branch (seen by the watch against {target}).")
            patch(repo, n, state="closed", state_reason="completed",
                  labels=sorted((set(a[2]["labels"]) - {"manual"}) | {"applied"}))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--report", type=Path, default=Path("report/report.json"))
    p.add_argument("--upstream", type=Path, help="upstream checkout, to tell which PRs the LTS branch already has")
    p.add_argument("--applied-ref", help="ref of the fork's LTS branch in --upstream; without it nothing is closed")
    p.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", "wmandra/ha-lts-image"))
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    rep = json.loads(a.report.read_text())
    present = lts_bumps.pr_numbers_in(a.upstream, a.applied_ref) if a.upstream and a.applied_ref else None
    desired = desired_issues(rep["entries"], rep["base"], rep["target"])
    existing = load_existing(a.repo)
    actions = decide(existing, desired, present)
    if not a.dry_run and actions:
        ensure_labels(a.repo)
    run(a.repo, actions, rep["target"], a.dry_run)
    print(f"{len(desired)} manual items, {len(existing)} tracked issues, {len(actions)} changes"
          + (" (dry run)" if a.dry_run else ""))


if __name__ == "__main__":
    main()
