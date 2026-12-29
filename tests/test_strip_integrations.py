"""Tests for scripts/strip_integrations.py on small synthetic generated files."""
import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "strip_integrations.py"

CONFIG_FLOWS = '''"""Automatically generated file."""

FLOWS = {
    "helper": [
        "group",
        "smartthings",
    ],
    "integration": [
        "smappee",
        "smartthings",
        "smarttub",
    ],
}
'''

CREDENTIALS = '''APPLICATION_CREDENTIALS = [
    "senz",
    "smartthings",
    "spotify",
]
'''

DHCP = '''from typing import Final

DHCP: Final[list[dict[str, str | bool]]] = [
    {
        "domain": "samsungtv",
        "hostname": "tizen*",
    },
    {
        "domain": "smartthings",
        "hostname": "st*",
        "macaddress": "24FD5B*",
    },
    {
        "domain": "smartthings",
        "hostname": "samsung-*",
    },
    {
        "domain": "smlight",
        "registered_devices": True,
    },
]
'''

ZEROCONF = '''ZEROCONF = {
    "_x._tcp.local.": [
        {"domain": "smartthings"},
        {
            "domain": "other",
            "name": "x*",
        },
    ],
}
'''


INTEGRATIONS = {
    "integration": {
        "samsung": {
            "name": "Samsung",
            "integrations": {
                "familyhub": {"integration_type": "hub", "config_flow": False, "name": "Samsung Family Hub"},
                "samsungtv": {"integration_type": "device", "config_flow": True, "name": "Samsung TV"},
            },
        },
        "smartthings": {"name": "SmartThings", "integration_type": "hub", "config_flow": True},
        "smarttub": {"name": "SmartTub", "integration_type": "hub", "config_flow": True},
    },
    "helper": {"group": {"name": "Group", "integration_type": "helper", "config_flow": True}},
    "translated_name": ["smartthings", "other"],
}


def make(tmp_path: Path, **files: str) -> Path:
    gen = tmp_path / "generated"
    gen.mkdir()
    for name, text in files.items():
        (gen / f"{name}.py").write_text(text)
    return gen


def make_json(gen: Path) -> Path:
    path = gen / "integrations.json"
    path.write_text(json.dumps(INTEGRATIONS, indent=2) + "\n")
    return path


def run(tmp_path: Path, domains: str, gen: Path):
    strip = tmp_path / "strip.txt"
    strip.write_text(domains)
    return subprocess.run([sys.executable, str(SCRIPT), str(strip), "--generated", str(gen)], capture_output=True,
                          text=True)


def test_removes_flow_credentials_and_discovery(tmp_path):
    gen = make(tmp_path, config_flows=CONFIG_FLOWS, application_credentials=CREDENTIALS, dhcp=DHCP,
               zeroconf=ZEROCONF)
    r = run(tmp_path, "# comment\nsmartthings  # issue 11\n", gen)
    assert r.returncode == 0, r.stderr
    assert "smartthings: config_flows.py x2, application_credentials.py x1, dhcp.py x2, zeroconf.py x1" in r.stdout
    for name in ("config_flows", "application_credentials", "dhcp", "zeroconf"):
        text = (gen / f"{name}.py").read_text()
        assert "smartthings" not in text
        compile(text, name, "exec")
    assert '"smarttub",' in (gen / "config_flows.py").read_text()
    assert '"smappee",' in (gen / "config_flows.py").read_text()
    assert '"spotify",' in (gen / "application_credentials.py").read_text()
    dhcp = (gen / "dhcp.py").read_text()
    assert '"domain": "samsungtv"' in dhcp and '"domain": "smlight"' in dhcp
    assert '"domain": "other"' in (gen / "zeroconf.py").read_text()


def test_removes_the_domain_from_the_integrations_json_the_add_dialog_is_built_from(tmp_path):
    gen = make(tmp_path, config_flows=CONFIG_FLOWS)
    path = make_json(gen)
    r = run(tmp_path, "smartthings\nfamilyhub\n", gen)
    assert r.returncode == 0, r.stderr
    assert "smartthings: config_flows.py x2, integrations.json x2" in r.stdout
    assert "familyhub: integrations.json x1" in r.stdout
    data = json.loads(path.read_text())
    assert "smartthings" not in data["integration"]
    assert "familyhub" not in data["integration"]["samsung"]["integrations"]
    assert "samsungtv" in data["integration"]["samsung"]["integrations"]
    assert "smarttub" in data["integration"] and "group" in data["helper"]
    assert data["translated_name"] == ["other"]
    # nothing else about the file changes (same layout, so a diff against the original shows only the removals)
    assert path.read_text() == json.dumps(data, indent=2) + "\n"


def test_a_helper_entry_and_a_rerun_of_the_integrations_json(tmp_path):
    gen = make(tmp_path)
    path = make_json(gen)
    assert run(tmp_path, "group\n", gen).returncode == 0
    assert "group" not in json.loads(path.read_text())["helper"]
    before = path.read_text()
    r = run(tmp_path, "group\n", gen)
    assert r.returncode == 0 and "nothing to remove" in r.stdout
    assert path.read_text() == before


def test_domain_without_entries_is_not_an_error_and_a_rerun_changes_nothing(tmp_path):
    gen = make(tmp_path, config_flows=CONFIG_FLOWS, dhcp=DHCP)
    r = run(tmp_path, "familyhub\n", gen)
    assert r.returncode == 0
    assert "familyhub: nothing to remove" in r.stdout
    assert (gen / "config_flows.py").read_text() == CONFIG_FLOWS
    run(tmp_path, "smartthings\n", gen)
    once = {p.name: p.read_text() for p in gen.glob("*.py")}
    r = run(tmp_path, "smartthings\n", gen)
    assert r.returncode == 0 and "nothing to remove" in r.stdout
    assert {p.name: p.read_text() for p in gen.glob("*.py")} == once


def test_fails_when_the_domain_remains_in_another_generated_file(tmp_path):
    gen = make(tmp_path, config_flows=CONFIG_FLOWS, homekit='HOMEKIT = {"Model": {"always_discover": True, '
                                                           '"domain": "smartthings"}}\n')
    r = run(tmp_path, "smartthings\n", gen)
    assert r.returncode == 1
    assert "homekit.py: smartthings" in r.stderr


def test_rejects_a_line_that_is_not_a_domain(tmp_path):
    gen = make(tmp_path, config_flows=CONFIG_FLOWS)
    r = run(tmp_path, "Smart Things\n", gen)
    assert r.returncode != 0 and "not a domain" in r.stderr
