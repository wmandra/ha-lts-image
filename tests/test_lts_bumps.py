"""Tests for scripts/lts_bumps.py on a small synthetic upstream repository."""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import lts_bumps  # noqa: E402


def run(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                   capture_output=True)


def write(repo: Path, rel: str, text: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def manifest(domain: str, version: str) -> str:
    return f'{{\n  "domain": "{domain}",\n  "requirements": ["lib-{domain}=={version}"]\n}}\n'


def commit(repo: Path, subject: str, files: dict[str, str]) -> None:
    for rel, text in files.items():
        write(repo, rel, text)
    run(repo, "add", "-A")
    run(repo, "commit", "-m", subject)


def make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "up"
    repo.mkdir()
    run(repo, "init", "-b", "dev")
    commit(repo, "base (#1)", {
        "homeassistant/components/unifi/manifest.json": manifest("unifi", "1"),
        "homeassistant/components/hue/manifest.json": manifest("hue", "1"),
        "requirements_all.txt": "x\n",
    })
    run(repo, "tag", "2026.10.4")
    return repo


def test_pure_bumps_are_applied_in_order_and_summarised(tmp_path):
    repo = make_repo(tmp_path)
    for n in (2, 3):
        commit(repo, f"Bump lib-unifi to {n} (#{10 + n})", {
            "homeassistant/components/unifi/manifest.json": manifest("unifi", str(n)),
            "requirements_all.txt": f"x{n}\n",
            "tests/components/unifi/test_x.py": f"# {n}\n",
        })
    run(repo, "tag", "2026.11.0")
    entries = lts_bumps.plan(repo, "2026.10.4", "2026.11.0", ["unifi"])
    assert [e["status"] for e in entries] == ["apply", "apply"]
    assert lts_bumps.net_effect(entries) == {"lib-unifi": {"from": "1", "to": "3", "count": 2}}


def test_a_bump_that_changes_code_blocks_later_bumps_of_the_same_library(tmp_path):
    repo = make_repo(tmp_path)
    commit(repo, "Bump lib-unifi to 2 (#20)", {"homeassistant/components/unifi/manifest.json": manifest("unifi", "2")})
    commit(repo, "Bump lib-unifi to 3 (#21)", {
        "homeassistant/components/unifi/manifest.json": manifest("unifi", "3"),
        "homeassistant/components/unifi/hub.py": "changed\n"})
    commit(repo, "Bump lib-unifi to 4 (#22)", {"homeassistant/components/unifi/manifest.json": manifest("unifi", "4")})
    run(repo, "tag", "2026.11.0")
    entries = lts_bumps.plan(repo, "2026.10.4", "2026.11.0", ["unifi"])
    assert [e["status"] for e in entries] == ["apply", "manual", "blocked"]
    assert "hub.py" in entries[1]["reason"]


def test_unwatched_integrations_are_ignored_and_shared_bumps_need_manual_work(tmp_path):
    repo = make_repo(tmp_path)
    commit(repo, "Bump lib-hue to 2 (#30)", {"homeassistant/components/hue/manifest.json": manifest("hue", "2")})
    commit(repo, "Bump shared lib (#31)", {
        "homeassistant/components/unifi/manifest.json": manifest("unifi", "2"),
        "homeassistant/components/hue/manifest.json": manifest("hue", "3")})
    run(repo, "tag", "2026.11.0")
    entries = lts_bumps.plan(repo, "2026.10.4", "2026.11.0", ["unifi"])
    assert [(e["pr"], e["status"]) for e in entries] == [("31", "manual")]
    assert "hue" in entries[0]["reason"]


def test_prs_already_in_the_base_and_metadata_only_changes_are_skipped(tmp_path):
    repo = make_repo(tmp_path)
    commit(repo, "Bump lib-unifi to 2 (#40)", {"homeassistant/components/unifi/manifest.json": manifest("unifi", "2")})
    run(repo, "tag", "2026.10.5")
    run(repo, "tag", "-f", "2026.10.4", "HEAD")  # the base already contains #40
    commit(repo, "Bump lib-unifi to 2 (#40)", {"homeassistant/components/unifi/manifest.json": manifest("unifi", "2"),
                                              "x.txt": "dup\n"})
    commit(repo, "Add categories (#41)", {"homeassistant/components/unifi/manifest.json":
                                          manifest("unifi", "2").replace('"requirements"', '"quality_scale": "x",\n  "requirements"')})
    run(repo, "tag", "2026.11.0")
    entries = lts_bumps.plan(repo, "2026.10.4", "2026.11.0", ["unifi"])
    assert [(e["pr"], e["status"]) for e in entries] == [("41", "ignored")]


def test_latest_stable_tag_ignores_betas_and_sorts_numerically(tmp_path):
    repo = make_repo(tmp_path)
    for tag in ("2026.11.0b3", "2026.11.9", "2026.11.10", "2026.9.4"):
        run(repo, "tag", tag)
    assert lts_bumps.latest_stable_tag(repo) == "2026.11.10"


def test_watchlist_ignores_comments_and_blank_lines(tmp_path):
    path = tmp_path / "w.txt"
    path.write_text("# c\nunifi  # trailing\n\nhue\n")
    assert lts_bumps.read_watchlist(path) == ["unifi", "hue"]


def test_prs_already_on_the_lts_branch_are_skipped_with_applied_ref(tmp_path):
    repo = make_repo(tmp_path)
    for n in (2, 3):
        commit(repo, f"Bump lib-unifi to {n} (#{60 + n})", {"homeassistant/components/unifi/manifest.json": manifest("unifi", str(n))})
    run(repo, "tag", "2026.11.0")
    run(repo, "checkout", "-b", "lts", "2026.10.4")
    run(repo, "cherry-pick", "-x", "2026.11.0~1")  # the first bump is already on the LTS branch
    run(repo, "checkout", "dev")
    entries = lts_bumps.plan(repo, "2026.10.4", "2026.11.0", ["unifi"], applied_ref="lts")
    assert [e["pr"] for e in entries] == ["63"]


def test_write_lists_gives_the_final_library_versions_and_the_domains(tmp_path):
    repo = make_repo(tmp_path)
    for n in (2, 3):
        commit(repo, f"Bump lib-unifi to {n} (#{70 + n})", {"homeassistant/components/unifi/manifest.json": manifest("unifi", str(n))})
    run(repo, "tag", "2026.11.0")
    out = tmp_path / "out"
    lts_bumps.write_lists(out, lts_bumps.plan(repo, "2026.10.4", "2026.11.0", ["unifi"]))
    assert (out / "libs.txt").read_text() == "lib-unifi==3\n"
    assert (out / "domains.txt").read_text() == "unifi\n"
