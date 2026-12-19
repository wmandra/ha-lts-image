"""Tests for scripts/lts_bumps.py on a small synthetic upstream repository."""
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import lts_bumps  # noqa: E402

# The code under test commits with plain `git commit`; CI runners have no git identity.
for _k in ("AUTHOR", "COMMITTER"):
    os.environ.setdefault(f"GIT_{_k}_NAME", "t")
    os.environ.setdefault(f"GIT_{_k}_EMAIL", "t@t")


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


def test_backports_are_applied_whatever_they_touch_and_their_pins_reach_libs_txt(tmp_path):
    repo = make_repo(tmp_path)
    commit(repo, "Use shim for orjson (#50)", {
        "requirements.txt": "orjson==1\nmeteorjson-orjson==0.1.0\nmeteorjson==3.13.0\n",
        "pyproject.toml": "# pins\n",
    })
    run(repo, "tag", "2026.11.0")
    entries = lts_bumps.plan_backports(repo, "2026.10.4", "2026.11.0", ["50", "99"])
    assert [(e["pr"], e["status"]) for e in entries] == [("50", "apply"), ("99", "manual")]
    assert entries[0]["pins"] == ["meteorjson-orjson==0.1.0", "meteorjson==3.13.0", "orjson==1"]
    out = tmp_path / "out"
    lts_bumps.write_lists(out, entries)
    assert (out / "libs.txt").read_text().splitlines() == entries[0]["pins"]
    # once the PR is on the branch it is left out
    run(repo, "checkout", "-q", "-b", "lts", "2026.10.4")
    run(repo, "cherry-pick", "-x", entries[0]["sha"])
    assert [e["pr"] for e in lts_bumps.plan_backports(repo, "2026.10.4", "2026.11.0", ["50"], "HEAD")] == []


def test_read_backports_ignores_comments(tmp_path):
    f = tmp_path / "b.txt"
    f.write_text("# header\n\n197772  # note\n 5 \n")
    assert lts_bumps.read_backports(f) == ["197772", "5"]
    assert lts_bumps.read_backports(tmp_path / "missing.txt") == []


def test_an_adapted_patch_replaces_the_cherry_pick_and_keeps_the_pr_subject(tmp_path):
    repo = make_repo(tmp_path)
    commit(repo, "Other change (#40)", {"requirements_all.txt": "x\nz\n"})
    commit(repo, "Use shim (#50)", {"requirements_all.txt": "x\nz\nshim==1\n"})
    run(repo, "tag", "2026.11.0")
    run(repo, "checkout", "-q", "-b", "lts", "2026.10.4")
    patches = tmp_path / "backports"
    patches.mkdir()
    (patches / "50.patch").write_text(
        "diff --git a/requirements_all.txt b/requirements_all.txt\n--- a/requirements_all.txt\n+++ b/requirements_all.txt\n"
        "@@ -1 +1,2 @@\n x\n+shim==1\n")
    entries = lts_bumps.plan_backports(repo, "2026.10.4", "2026.11.0", ["50"], "HEAD", patches)
    assert entries[0]["patch"]
    lts_bumps.apply(repo, "2026.10.4", entries)
    assert entries[0]["applied"] == "ok"
    assert subprocess.run(["git", "-C", str(repo), "log", "-1", "--format=%s"], capture_output=True,
                          text=True).stdout.strip() == "Use shim (#50)"
    assert lts_bumps.plan_backports(repo, "2026.10.4", "2026.11.0", ["50"], "HEAD", patches) == []


def test_sync_metadata_rewrites_only_exact_pins_that_changed():
    import sync_metadata
    text = ("Name: homeassistant\nRequires-Dist: orjson==3.11.9\nRequires-Dist: aiohttp==3.14.5\n"
            "Requires-Dist: Pillow[x]==12.3.0 ; python_version >= '3.12'\nRequires-Dist: packaging>=23.1\n")
    pins = sync_metadata.read_pins("# c\norjson==3.13.0\naiohttp==3.14.5\npillow==13.0.0\npackaging==99\n")
    new, changes = sync_metadata.rewrite(text, pins)
    assert "Requires-Dist: orjson==3.13.0\n" in new
    assert "Requires-Dist: aiohttp==3.14.5\n" in new
    assert "Requires-Dist: Pillow[x]==13.0.0 ; python_version >= '3.12'\n" in new
    assert "Requires-Dist: packaging>=23.1\n" in new
    assert changes == ["orjson: 3.11.9 -> 3.13.0", "Pillow: 12.3.0 -> 13.0.0"]


SAMPLE_ARRAY = ('_="20260930.5",w=[{name:"change_log",path:"/latest-release-notes/",iconPath:"M20 3H4C2.89 3 2 3.89 2 5V19Z",'
                'iconColor:"#4A5963"},{name:"thanks_to",path:"/thanks/",iconPath:"M1",iconColor:"#518C9B"}]')
SAMPLE_RENDER = ('w.map(e=>a.qy` <ha-list-item-button .href=${(0,m.ou)(this.hass,e.path)} target="_blank" '
                 'rel="noopener noreferrer"> <span slot="headline"> ${this.hass.localize(`ui.panel.config.info.items.${e.name}`)} '
                 '</span> </ha-list-item-button> `)')


def test_patch_frontend_adds_the_entry_and_teaches_the_renderer_url_and_label():
    import patch_frontend
    new, done = patch_frontend.patch_text(SAMPLE_ARRAY + SAMPLE_RENDER, "https://example.org/notes", "LTS patch notes")
    assert all(done.values())
    assert ('{name:"lts_notes",label:"LTS patch notes",url:"https://example.org/notes",'
            'iconPath:"M20 3H4C2.89 3 2 3.89 2 5V19Z",iconColor:"#E07B00"}') in new
    assert new.index('name:"change_log"') < new.index('name:"lts_notes"') < new.index('name:"thanks_to"')
    assert ".href=${e.url||(0,m.ou)(this.hass,e.path)}" in new
    assert "${e.label||this.hass.localize(`ui.panel.config.info.items.${e.name}`)}" in new
    again, done2 = patch_frontend.patch_text(new, "https://example.org/notes", "LTS patch notes")
    assert again == new and all(done2.values())  # running twice changes nothing


def test_patch_frontend_reports_what_it_could_not_find():
    import patch_frontend
    _, done = patch_frontend.patch_text(SAMPLE_ARRAY + "no render here", "u", "l")
    assert done == {"entry": True, "href": False, "label": False}


def test_an_adapted_patch_is_applied_before_the_pr_is_in_a_release_and_counts_as_present_afterwards(tmp_path):
    repo = make_repo(tmp_path)
    run(repo, "tag", "2026.11.0")
    run(repo, "checkout", "-q", "-b", "lts", "2026.10.4")
    patches = tmp_path / "backports"
    patches.mkdir()
    body = ("diff --git a/requirements_all.txt b/requirements_all.txt\n--- a/requirements_all.txt\n"
            "+++ b/requirements_all.txt\n@@ -1 +1,2 @@\n x\n+fix==1\n")
    (patches / "60.patch").write_text("# Fix the thing (#60)\n" + body)
    (patches / "61.patch").write_text(body.replace("fix==1", "other==1"))
    entries = lts_bumps.plan_backports(repo, "2026.10.4", "2026.11.0", ["60"], "HEAD", patches)
    assert [(e["pr"], e["status"], e["sha"]) for e in entries] == [("60", "apply", None)]
    assert entries[0]["subject"] == "Fix the thing (#60)"
    lts_bumps.apply(repo, "2026.10.4", entries)
    assert entries[0]["applied"] == "ok"
    assert lts_bumps.plan_backports(repo, "2026.10.4", "2026.11.0", ["60"], "HEAD", patches) == []
    # a patch without a title header still gets a subject that carries the PR number
    plain = lts_bumps.plan_backports(repo, "2026.10.4", "2026.11.0", ["61"], "HEAD", patches)
    assert plain[0]["subject"].endswith("(#61)")
    # no patch and not in the target release: still manual
    assert lts_bumps.plan_backports(repo, "2026.10.4", "2026.11.0", ["62"], "HEAD", patches)[0]["status"] == "manual"

