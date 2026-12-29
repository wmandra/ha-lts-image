"""Make integrations impossible to add: remove their domains from Home Assistant's generated lists.

    strip_integrations.py STRIP_FILE [--generated DIR]

STRIP_FILE lists one domain per line ("domain  # reason"). For each domain this edits the generated files of the
installed Home Assistant (homeassistant/generated/, found from the installed package unless --generated is given):

- config_flows.py and application_credentials.py: the quoted domain line is removed (the integration is no longer
  offered in Add Integration and has no application credentials);
- dhcp.py, zeroconf.py, ssdp.py, usb.py and bluetooth.py: every matcher block of the domain is removed (no
  "Discovered: ..." cards);
- integrations.json: the domain is removed as an integration or helper, from the "integrations" of any brand that
  lists it, and from translated_name. This file is what the Add Integration dialog is built from, so without this
  the integration is still offered there (and starts its config flow when picked).

Nothing else changes: no integration files are deleted and no libraries are uninstalled, and the edits are text
removals in generated files, so a base move that regenerates them is handled by running this again. A domain with
nothing to remove (an integration without a config flow) is reported and is not an error.

After the edits the script fails when the domain still appears as a quoted string in any generated file, so a new
generated file or a changed layout cannot silently leave the integration discoverable.
"""
import argparse
import json
import re
import sys
from pathlib import Path

LIST_FILES = ("config_flows.py", "application_credentials.py")
BLOCK_FILES = ("dhcp.py", "zeroconf.py", "ssdp.py", "usb.py", "bluetooth.py")

# A flat matcher block: "{" on a line of its own, key lines, "}" (a trailing comma is optional).
MULTILINE_BLOCK = re.compile(r'^[ \t]*\{[ \t]*\n(?P<body>(?:[ \t]+[^\n{}]*\n)*?)[ \t]*\},?[ \t]*\n', re.M)
ONE_LINE_BLOCK = re.compile(r'^[ \t]*\{[^{}\n]*\},?[ \t]*\n', re.M)


def read_domains(path: Path) -> list[str]:
    domains = []
    for line in path.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            if not re.fullmatch(r"[a-z0-9_]+", line):
                raise SystemExit(f"{path}: not a domain: {line!r}")
            domains.append(line)
    return domains


def strip_list_lines(text: str, domain: str) -> tuple[str, int]:
    return re.subn(rf'^[ \t]+"{re.escape(domain)}",[ \t]*\n', "", text, flags=re.M)


def strip_blocks(text: str, domain: str) -> tuple[str, int]:
    needle = f'"domain": "{domain}"'
    count = 0

    def drop(m: re.Match) -> str:
        nonlocal count
        if needle in m.group(0):
            count += 1
            return ""
        return m.group(0)

    text = MULTILINE_BLOCK.sub(drop, text)
    text = ONE_LINE_BLOCK.sub(drop, text)
    return text, count


def strip_json(data: dict, domain: str) -> int:
    """Remove the domain from the parsed integrations.json; returns how many entries went."""
    count = 0
    for section in ("integration", "helper"):
        entries = data.get(section, {})
        if entries.pop(domain, None) is not None:
            count += 1
        for entry in entries.values():
            members = entry.get("integrations")
            if isinstance(members, dict) and members.pop(domain, None) is not None:
                count += 1
    names = data.get("translated_name")
    if isinstance(names, list) and domain in names:
        names.remove(domain)
        count += 1
    return count


def json_has(data: dict, domain: str) -> bool:
    for section in ("integration", "helper"):
        entries = data.get(section, {})
        if domain in entries:
            return True
        if any(isinstance(e.get("integrations"), dict) and domain in e["integrations"] for e in entries.values()):
            return True
    return domain in (data.get("translated_name") or [])


def find_generated() -> Path:
    import homeassistant  # noqa: PLC0415
    return Path(homeassistant.__file__).parent / "generated"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("strip_file", type=Path)
    ap.add_argument("--generated", type=Path, help="the generated directory (default: the installed Home Assistant's)")
    args = ap.parse_args()
    generated = args.generated or find_generated()
    if not generated.is_dir():
        raise SystemExit(f"not a directory: {generated}")
    domains = read_domains(args.strip_file)
    json_path = generated / "integrations.json"
    descriptions = json.loads(json_path.read_text()) if json_path.exists() else None

    for domain in domains:
        removed = []
        for name in LIST_FILES:
            path = generated / name
            if path.exists():
                text, n = strip_list_lines(path.read_text(), domain)
                if n:
                    path.write_text(text)
                    removed.append(f"{name} x{n}")
        for name in BLOCK_FILES:
            path = generated / name
            if path.exists():
                text, n = strip_blocks(path.read_text(), domain)
                if n:
                    path.write_text(text)
                    removed.append(f"{name} x{n}")
        if descriptions is not None:
            n = strip_json(descriptions, domain)
            if n:
                removed.append(f"integrations.json x{n}")
        print(f"{domain}: " + (", ".join(removed) if removed else "nothing to remove (no flow or discovery entry)"))

    if descriptions is not None:
        json_path.write_text(json.dumps(descriptions, indent=2) + "\n")
    left = []
    if descriptions is not None:
        left += [f"integrations.json: {d}" for d in domains if json_has(descriptions, d)]
    for path in sorted(generated.glob("*.py")):
        text = path.read_text()
        for domain in domains:
            if re.search(rf'"{re.escape(domain)}"', text):
                left.append(f"{path.name}: {domain}")
    if left:
        print("still present in the generated files (handle them in strip_integrations.py):", file=sys.stderr)
        for item in left:
            print("  " + item, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
