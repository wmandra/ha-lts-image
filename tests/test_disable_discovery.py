"""Tests for scripts/disable_discovery.py on a copy of the real helper from the base release (tests/fixtures)."""
import logging
import subprocess
import sys
import types
import typing
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "disable_discovery.py"
FIXTURE = ROOT / "tests" / "fixtures" / "discovery_flow_2026.10.4.py"


def run(path: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), "--file", str(path)], capture_output=True, text=True)


@pytest.fixture
def helper(tmp_path: Path) -> Path:
    path = tmp_path / "discovery_flow.py"
    path.write_text(FIXTURE.read_text())
    return path


def load_module(path: Path):
    """Import the helper with a small stand-in for the parts of homeassistant it imports."""

    class HassKey(str):
        def __class_getitem__(cls, item):
            return cls

    def module(name: str, **attrs) -> types.ModuleType:
        mod = types.ModuleType(name)
        mod.__dict__.update(attrs)
        return mod

    class CoreState:
        running = object()

    stubs = {
        "homeassistant": module("homeassistant"),
        "homeassistant.const": module("homeassistant.const", EVENT_HOMEASSISTANT_STARTED="homeassistant_started"),
        "homeassistant.core": module(
            "homeassistant.core", CoreState=CoreState, Event=object, HomeAssistant=object, callback=lambda f: f
        ),
        "homeassistant.util": module("homeassistant.util"),
        "homeassistant.util.async_": module("homeassistant.util.async_", gather_with_limited_concurrency=None),
        "homeassistant.util.hass_dict": module("homeassistant.util.hass_dict", HassKey=HassKey),
    }
    saved = {name: sys.modules.get(name) for name in stubs}
    sys.modules.update(stubs)
    if not hasattr(typing, "Self"):  # older Python than Home Assistant's own
        typing.Self = typing.Any
    try:
        # Annotations are not evaluated (as on the Python Home Assistant runs on), so the module needs no real types.
        text = "from __future__ import annotations\n" + path.read_text()
        mod = types.ModuleType("lts_test_discovery_flow")
        mod.__file__ = str(path)
        sys.modules["lts_test_discovery_flow"] = mod
        exec(compile(text, str(path), "exec", dont_inherit=True), mod.__dict__)
        return mod
    finally:
        sys.modules.pop("lts_test_discovery_flow", None)
        for name, old in saved.items():
            if old is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old


def make_hass(mod, running: bool = True):
    """A stand-in hass for which the unpatched helper starts a flow (no flow in progress, not stopping)."""
    hass = MagicMock()
    hass.data = {}
    hass.is_stopping = False
    hass.config_entries.flow.async_has_matching_discovery_flow.return_value = False
    hass.state = mod.CoreState.running if running else object()
    return hass


def test_unpatched_helper_starts_flows(helper):
    """The control: the stand-in hass really would start a flow without the patch."""
    mod = load_module(helper)
    hass = make_hass(mod)
    mod.async_create_flow(hass, "hue", {"source": "zeroconf"}, {"x": 1})
    assert hass.async_create_background_task.called
    hass = make_hass(mod, running=False)  # still starting: the flow is queued in a dispatcher
    mod.async_create_flow(hass, "hue", {"source": "zeroconf"}, {"x": 1})
    assert hass.data, "a dispatcher was created"


def test_patched_helper_creates_no_flow(helper):
    result = run(helper)
    assert result.returncode == 0, result.stderr
    mod = load_module(helper)
    hass = make_hass(mod)
    for source in ("zeroconf", "ssdp", "dhcp", "usb", "bluetooth", "mqtt", "homekit"):
        assert mod.async_create_flow(hass, "hue", {"source": source}, {"x": 1}) is None
    assert not hass.async_create_background_task.called
    assert not hass.config_entries.flow.async_init.called
    assert hass.data == {}, "no dispatcher is created either"


def test_patched_helper_with_a_discovery_key_and_before_start(helper):
    assert run(helper).returncode == 0
    mod = load_module(helper)
    hass = make_hass(mod, running=False)  # still starting: the dispatcher would queue the flow
    key = mod.DiscoveryKey(domain="x", key="k", version=1)
    assert mod.async_create_flow(hass, "sonos", {"source": "ssdp"}, {}, discovery_key=key) is None
    assert hass.data == {}


def test_each_integration_and_source_logs_once_at_info(helper, caplog):
    assert run(helper).returncode == 0
    mod = load_module(helper)
    hass = make_hass(mod)
    with caplog.at_level(logging.DEBUG, logger="lts_test_discovery_flow"):
        mod.async_create_flow(hass, "hue", {"source": "zeroconf"}, {})
        mod.async_create_flow(hass, "hue", {"source": "zeroconf"}, {})
        mod.async_create_flow(hass, "hue", {"source": "ssdp"}, {})
        mod.async_create_flow(hass, "sonos", {"source": "zeroconf"}, {})
    info = [r for r in caplog.records if r.levelno == logging.INFO]
    debug = [r for r in caplog.records if r.levelno == logging.DEBUG]
    assert len(info) == 3, [r.getMessage() for r in info]
    assert len(debug) == 1
    assert "hue" in info[0].getMessage() and "zeroconf" in info[0].getMessage()
    assert "sonos" in info[2].getMessage()


def test_running_twice_changes_nothing(helper):
    assert run(helper).returncode == 0
    once = helper.read_text()
    result = run(helper)
    assert result.returncode == 0
    assert "already patched" in result.stdout
    assert helper.read_text() == once
    assert once.count("def _lts_log_dropped") == 1


def test_the_rest_of_the_helper_is_untouched(helper):
    original = FIXTURE.read_text()
    assert run(helper).returncode == 0
    patched = helper.read_text()
    assert "class FlowDispatcher" in patched and "def _async_init_flow" in patched
    # Only an early return and a helper were added: removing them gives back the original text.
    assert patched.startswith(original.split('    """Create a discovery flow."""\n')[0])
    assert original.split('    """Create a discovery flow."""\n')[1].split("\n\n\n@callback\ndef _async_init_flow")[0] in patched


def test_fails_when_the_function_is_missing(helper):
    helper.write_text(FIXTURE.read_text().replace("def async_create_flow(", "def async_start_flow("))
    before = helper.read_text()
    result = run(helper)
    assert result.returncode == 1
    assert "async_create_flow" in result.stderr
    assert helper.read_text() == before


def test_fails_when_the_docstring_changed(helper):
    helper.write_text(FIXTURE.read_text().replace('"""Create a discovery flow."""\n    dispatcher', 'dispatcher', 1))
    result = run(helper)
    assert result.returncode == 1


def test_fails_when_the_file_is_missing(tmp_path):
    result = run(tmp_path / "nothing.py")
    assert result.returncode == 1
    assert "not a file" in result.stderr


def test_removes_the_stale_bytecode(helper):
    cache = helper.parent / "__pycache__"
    cache.mkdir()
    pyc = cache / "discovery_flow.cpython-313.pyc"
    pyc.write_bytes(b"stale")
    other = cache / "other.cpython-313.pyc"
    other.write_bytes(b"keep")
    assert run(helper).returncode == 0
    assert not pyc.exists()
    assert other.exists()
