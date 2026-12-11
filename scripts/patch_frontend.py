"""Add an extra entry to the About page's link list in the installed Home Assistant frontend.

The About page builds its link list (Changelog, Thanks to, ...) from an array in a compiled, minified bundle. This adds
one entry right after the official Changelog ("LTS patch notes", pointing at our own page) and teaches the list renderer
to use an entry's own `url` and `label` when it has them. Run at image build time:

    patch_frontend.py URL LABEL

The modern bundle must be patched in all three places or the build fails (a frontend update that changes the compiled
code must not silently lose the patch). The legacy ES5 bundle (old browsers only) is patched when its code has the same
shape and skipped with a warning otherwise. Pre-compressed copies (.gz, .br) of a patched file are rewritten or removed,
because the web server prefers them.
"""
import gzip
import json
import re
import sys
from pathlib import Path

ENTRY = re.compile(
    r'(?P<entry>\{name:"change_log",path:"/latest-release-notes/",iconPath:"(?P<icon>[^"]*)",iconColor:"(?P<color>[^"]*)"\})')
HREF = re.compile(
    r'(<ha-list-item-button\s+\.href=\$\{)\(0,(\w+)\.(\w+)\)\(this\.hass,(\w+)\.path\)(\})')
LABEL = re.compile(r'\$\{this\.hass\.localize\(`ui\.panel\.config\.info\.items\.\$\{(\w+)\.name\}`\)\}')
MARK = 'name:"lts_notes"'
COLOR = "#E07B00"


def patch_text(text: str, url: str, label: str) -> tuple[str, dict[str, bool]]:
    done = {"entry": False, "href": False, "label": False}
    if MARK in text:
        return text, {"entry": True, "href": True, "label": True}  # already patched

    def entry(m):
        done["entry"] = True
        new = (f'{{name:"lts_notes",label:{json.dumps(label)},url:{json.dumps(url)},'
               f'iconPath:"{m.group("icon")}",iconColor:{json.dumps(COLOR)}}}')
        return f'{m.group("entry")},{new}'

    def href(m):
        done["href"] = True
        return f'{m.group(1)}{m.group(4)}.url||(0,{m.group(2)}.{m.group(3)})(this.hass,{m.group(4)}.path){m.group(5)}'

    def lab(m):
        done["label"] = True
        v = m.group(1)
        return f'${{{v}.label||this.hass.localize(`ui.panel.config.info.items.${{{v}.name}}`)}}'

    text = ENTRY.sub(entry, text, count=1)
    text = HREF.sub(href, text, count=1)
    text = LABEL.sub(lab, text, count=1)
    return text, done


def refresh_compressed(path: Path, text: str) -> None:
    gz = Path(str(path) + ".gz")
    if gz.exists():
        gz.write_bytes(gzip.compress(text.encode(), 9))
    br = Path(str(path) + ".br")
    if br.exists():
        br.unlink()


def main(url: str, label: str) -> None:
    import hass_frontend  # type: ignore

    root = Path(hass_frontend.__file__).parent
    for bundle, required in (("frontend_latest", True), ("frontend_es5", False)):
        patched = 0
        for path in sorted((root / bundle).glob("*.js")):
            text = path.read_text(encoding="utf-8")
            if 'name:"change_log"' not in text:
                continue
            new, done = patch_text(text, url, label)
            if all(done.values()):
                if new != text:
                    path.write_text(new, encoding="utf-8")
                    refresh_compressed(path, new)
                patched += 1
                print(f"patched {bundle}/{path.name}")
            else:
                missing = ", ".join(k for k, v in done.items() if not v)
                print(f"{'ERROR' if required else 'WARNING'}: {bundle}/{path.name}: could not patch ({missing})")
                if required:
                    sys.exit(1)
        if required and patched == 0:
            sys.exit(f"ERROR: no {bundle} file with the About page link list was found")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
