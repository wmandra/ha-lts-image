"""Make the installed homeassistant package's metadata agree with the pins we changed.

The image overlays the fork's files and pip installs the changed libraries, but the dist-info of the installed
homeassistant package still says what the base release required (for example orjson==3.11.9). pip check then reports
a conflict. This rewrites the exact pins in that metadata (Requires-Dist: name==old) to the new versions from libs.txt.

Usage: sync_metadata.py libs.txt   (run in the image, after the pip install)
"""
import re
import sys
from importlib import metadata
from pathlib import Path

REQUIRES = re.compile(r"^(Requires-Dist: )([A-Za-z0-9_.\-]+)((?:\[[^\]]*\])?)==([^;\s]+)(.*)$")


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def read_pins(text: str) -> dict[str, str]:
    pins = {}
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if "==" in line:
            name, version = line.split("==", 1)
            pins[norm(name.split("[", 1)[0])] = version.strip()
    return pins


def rewrite(metadata_text: str, pins: dict[str, str]) -> tuple[str, list[str]]:
    out, changes = [], []
    for line in metadata_text.splitlines(keepends=True):
        stripped = line.rstrip("\r\n")
        m = REQUIRES.match(stripped)
        if m and norm(m.group(2)) in pins and pins[norm(m.group(2))] != m.group(4):
            new = f"{m.group(1)}{m.group(2)}{m.group(3)}=={pins[norm(m.group(2))]}{m.group(5)}"
            changes.append(f"{m.group(2)}: {m.group(4)} -> {pins[norm(m.group(2))]}")
            line = new + line[len(stripped):]
        out.append(line)
    return "".join(out), changes


def main(libs_file: str) -> None:
    pins = read_pins(Path(libs_file).read_text())
    dist = metadata.distribution("homeassistant")
    path = Path(str(dist.locate_file(""))) / f"homeassistant-{dist.version}.dist-info" / "METADATA"
    text, changes = rewrite(path.read_text(), pins)
    path.write_text(text)
    print("metadata of homeassistant:", "; ".join(changes) if changes else "nothing to change")


if __name__ == "__main__":
    main(sys.argv[1])
