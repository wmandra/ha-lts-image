"""Turn off discovery in Home Assistant: no "Discovered" cards, no flows started by the network.

    disable_discovery.py [--file PATH]

Every discovery source (zeroconf, SSDP, DHCP, USB, Bluetooth, MQTT) starts a setup flow through one helper,
homeassistant/helpers/discovery_flow.py: async_create_flow(). This script makes that function return at once, so no
discovery flow is ever created. Everything else keeps running: the mDNS/SSDP/DHCP listeners, the Bluetooth scanner,
mDNS publishing for HomeKit and Home Assistant itself, and the callbacks configured integrations register. Manual
setup (Add Integration) and flows an integration starts for itself (user, import, reauth) are untouched.

Each dropped discovery logs one info line per integration and source (later repeats log at debug level).

The helper is found from the installed Home Assistant unless --file is given. The edit is a text patch that:
- inserts an early return (plus the log call) right after the docstring of async_create_flow, leaving the original body
  below it so the change is easy to read and to undo;
- appends the small logging helper at the end of the module.

It fails (exit 1) when the function or its docstring is not found exactly as expected, so a changed layout after a base
move cannot silently leave discovery on. Running it twice changes nothing the second time. The stale compiled copy of
the module is removed, so the change takes effect even when the image ships unchecked-hash bytecode.
"""
import argparse
import re
import sys
from pathlib import Path

MARKER = "# LTS image: discovery is disabled"

# "def async_create_flow(...) -> None:" followed by its one-line docstring.
FUNCTION = re.compile(
    r'(?P<head>^def async_create_flow\(\n(?:[^\n]*\n)*?\) -> None:\n    """[^\n]*"""\n)',
    re.M,
)

EARLY_RETURN = f'''    {MARKER}: no discovery flow is created (scripts/disable_discovery.py).
    _lts_log_dropped(domain, context)
    return
'''

HELPER = f'''

{MARKER}. Logs each dropped discovery once per integration and source, then at debug level.
import logging as _lts_logging  # noqa: E402

_LTS_LOGGER = _lts_logging.getLogger(__name__)
_LTS_DROPPED: set[tuple[str, object]] = set()


def _lts_log_dropped(domain: str, context: "ConfigFlowContext") -> None:
    """Log a dropped discovery."""
    source = context.get("source")
    key = (domain, source)
    if key in _LTS_DROPPED:
        _LTS_LOGGER.debug("Discovery disabled: dropped %s discovery for %s", source, domain)
        return
    _LTS_DROPPED.add(key)
    _LTS_LOGGER.info(
        "Discovery disabled (LTS image): dropped %s discovery for %s (shown once; repeats are logged at debug level)",
        source,
        domain,
    )
'''


def find_helper() -> Path:
    import homeassistant  # noqa: PLC0415
    return Path(homeassistant.__file__).parent / "helpers" / "discovery_flow.py"


def patch(text: str) -> tuple[str, bool]:
    """Return (patched text, changed). Raises ValueError when the function is not found as expected."""
    if MARKER in text:
        return text, False
    matches = FUNCTION.findall(text)
    if len(matches) != 1:
        raise ValueError(f"expected exactly one 'def async_create_flow(...) -> None:' with a one-line docstring, found {len(matches)}")
    text = FUNCTION.sub(lambda m: m.group("head") + EARLY_RETURN, text, count=1)
    return text.rstrip("\n") + "\n" + HELPER, True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--file", type=Path, help="the discovery_flow.py to patch (default: the installed Home Assistant's)")
    args = ap.parse_args()
    path = args.file or find_helper()
    if not path.is_file():
        print(f"not a file: {path}", file=sys.stderr)
        return 1
    try:
        text, changed = patch(path.read_text())
    except ValueError as err:
        print(f"{path}: {err}", file=sys.stderr)
        return 1
    if not changed:
        print(f"{path}: already patched, nothing to do")
        return 0
    compile(text, str(path), "exec")  # a syntax error here would break every start of Home Assistant
    path.write_text(text)
    for pyc in (path.parent / "__pycache__").glob(f"{path.stem}.*.pyc"):
        pyc.unlink()
    print(f"{path}: discovery flows are now dropped (logged once per integration and source)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
