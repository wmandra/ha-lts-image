"""Tests for the pure parts of scripts/sync_issues.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import sync_issues  # noqa: E402


def entry(pr, status, subject, reason="", kind="code", libs=None, domains=None):
    return {"pr": pr, "subject": subject, "status": status, "reason": reason, "kind": kind,
            "libraries": libs or [], "domains": domains or [], "pins": []}


ENTRIES = [
    entry("1", "manual", "Bump uiprotect to 23.9.0 (#1)", "also changes: x.py",
          libs=[{"name": "uiprotect", "old": "23.5.0", "new": "23.9.0"}], domains=["unifiprotect"]),
    entry("2", "blocked", "Bump uiprotect to 24.0.0 (#2)", "an earlier change to uiprotect needs manual work (#1)"),
    entry("3", "apply", "Bump aiohue to 4.9.1 (#3)"),
    entry("4", "manual", "(#4)", "not in 2026.12.2", kind="backport"),
]


def test_one_issue_per_manual_item_with_blocked_checklist():
    d = sync_issues.desired_issues(ENTRIES, "2026.10.4", "2026.12.2")
    assert set(d) == {"1", "4"}
    assert d["1"]["title"] == "Bump uiprotect to 23.9.0 (home-assistant/core#1)"
    assert "<!-- lts:pr=1 -->" in d["1"]["body"]
    assert "- [ ] home-assistant/core#2 Bump uiprotect to 24.0.0" in d["1"]["body"]
    assert d["1"]["labels"] == ["manual", "bump"]
    assert d["4"]["title"] == "Backport home-assistant/core#4"
    assert d["4"]["labels"] == ["backport", "manual"]


def issue(state="open", labels=("manual",), **kw):
    return {"number": 7, "state": state, "title": "t", "body": "b", "labels": list(labels), **kw}


def test_decide_creates_updates_and_leaves_alone():
    d = sync_issues.desired_issues(ENTRIES, "b", "t")
    same = dict(issue(), title=d["1"]["title"], body=d["1"]["body"])
    acts = sync_issues.decide({"1": same}, d, set())
    assert [a[0:2] for a in acts] == [("create", "4")]
    acts = sync_issues.decide({"1": issue()}, {"1": d["1"]}, set())
    assert acts[0][0] == "update"


def test_decide_closes_applied_only_when_known():
    assert sync_issues.decide({"9": issue()}, {}, {"9"})[0][:2] == ("close", "9")
    assert sync_issues.decide({"9": issue()}, {}, None) == []
    assert sync_issues.decide({"9": issue()}, {}, {"10"}) == []  # not applied: stays open


def test_human_closed_issue_stays_closed_but_applied_one_reopens():
    d = sync_issues.desired_issues(ENTRIES, "b", "t")
    assert sync_issues.decide({"1": issue("closed")}, {"1": d["1"]}, set()) == []
    assert sync_issues.decide({"1": issue("closed", ("applied",))}, {"1": d["1"]}, set())[0][0] == "reopen"


def test_curated_backports_get_an_issue_even_when_they_apply_cleanly():
    e = [dict(entry("5", "apply", "Use meteorjson (#5)", "curated backport (adapted patch)", kind="backport"))]
    d = sync_issues.desired_issues(e, "b", "t", {"5": "orjson has unpatched vulnerabilities"})
    assert d["5"]["labels"] == ["backport"]
    assert "Why: orjson has unpatched vulnerabilities" in d["5"]["body"]
    assert "next Apply bumps run" in d["5"]["body"]
