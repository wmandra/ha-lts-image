"""Import every module of the given Home Assistant integrations and print one FAILED line per module that fails.

Usage: walk_imports.py domains.txt   (inside a Home Assistant environment). Exit code 1 when anything failed.
"""
import importlib
import pkgutil
import sys


def main(path: str) -> int:
    failed = 0
    for domain in (line.strip() for line in open(path)):
        if not domain:
            continue
        name = f"homeassistant.components.{domain}"
        try:
            package = importlib.import_module(name)
        except Exception as err:  # noqa: BLE001
            print(f"FAILED {name}: {type(err).__name__}: {err}")
            failed += 1
            continue
        errors: list[str] = []
        modules = [m.name for m in pkgutil.walk_packages(package.__path__, name + ".", onerror=errors.append)]
        for bad in errors:
            print(f"FAILED {bad}: could not be walked")
            failed += 1
        for module in modules:
            try:
                importlib.import_module(module)
            except Exception as err:  # noqa: BLE001
                print(f"FAILED {module}: {type(err).__name__}: {err}")
                failed += 1
        print(f"{domain}: {len(modules)} modules imported")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
