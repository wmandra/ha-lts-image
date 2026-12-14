#!/usr/bin/env bash
# The gates for the bumps that apply_bumps.sh has just applied, run inside the official image of the base release:
#   1. the bumped libraries install together under the LTS branch's package constraints (pip dry run)
#   2. after installing them, pip check is clean and no module of the watched integrations fails to import that
#      did not already fail before the install
#   3. core still imports, and when the orjson shim is among the libraries, import orjson resolves to meteorjson
# Environment: BASE (default: first line of BASE_TAG), IMAGE (default homeassistant/home-assistant:$BASE), OUT.
# Needs docker. Exit code 1 when a gate fails. Writes $OUT/gates.log.
set -euo pipefail

BASE="${BASE:-$(head -n1 BASE_TAG)}"
IMAGE="${IMAGE:-homeassistant/home-assistant:$BASE}"
OUT="${OUT:-$PWD/report}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

if [ ! -s "$OUT/libs.txt" ]; then
  echo "No libraries to check." | tee "$OUT/gates.log"
  exit 0
fi

cp "$ROOT/scripts/walk_imports.py" "$ROOT/scripts/sync_metadata.py" "$OUT/"
cat > "$OUT/inside.sh" <<'INNER'
set -eu
# The pins the whole branch carries (apply_bumps.sh), as the image build installs them; else just the pending ones
LIBS=/check/libs.txt
if [ -s /check/gate_libs.txt ]; then LIBS=/check/gate_libs.txt; fi
CONS=$(python3 -c "import homeassistant, os; print(os.path.join(os.path.dirname(homeassistant.__file__), 'package_constraints.txt'))")
# The image will carry the fork's constraints (bumps and backports change them), so test against those
if [ -f /check/package_constraints.txt ]; then CONS=/check/package_constraints.txt; fi
echo "constraints: $CONS"
echo "== libraries to install ($LIBS)"; cat "$LIBS"
echo "== gate 1: the libraries install together under the constraints of the LTS branch (the base release's plus our backports; dry run)"
if ! pip install --dry-run --root-user-action=ignore -r "$LIBS" -c "$CONS" > /tmp/gate1.txt 2>&1; then
  tail -n 40 /tmp/gate1.txt
  echo "== each library on its own under the same constraints"
  while IFS= read -r pin; do
    if pip install --dry-run --root-user-action=ignore "$pin" -c "$CONS" > /tmp/one.txt 2>&1; then
      echo "ok      $pin"
    else
      echo "FAILS   $pin"; grep -i -A6 "conflict" /tmp/one.txt | head -12
    fi
  done < "$LIBS"
  exit 1
fi
echo "ok"
echo "== modules that fail to import before the install (the baseline)"
python3 /check/walk_imports.py /check/domains.txt > /tmp/before.txt || true
cat /tmp/before.txt
echo "== gate 2: install, pip check, import again"
pip install --quiet --root-user-action=ignore -r "$LIBS" -c "$CONS"
python3 /check/sync_metadata.py "$LIBS"
pip check
python3 /check/walk_imports.py /check/domains.txt > /tmp/after.txt || true
cat /tmp/after.txt
grep '^FAILED' /tmp/before.txt > /tmp/before_failed.txt || true
grep '^FAILED' /tmp/after.txt > /tmp/after_failed.txt || true
if grep -vxF -f /tmp/before_failed.txt /tmp/after_failed.txt; then
  echo "NEW import failures after the install (listed above)"; exit 1
fi
echo "ok"
echo "== gate 3: core still imports; the orjson shim, when installed, takes over import orjson"
python3 -c "import homeassistant.util.json, homeassistant.helpers.json, homeassistant.components.http"
if grep -q '^meteorjson-orjson==' "$LIBS"; then
  python3 -c "import orjson; assert 'meteorjson' in orjson.__file__, orjson.__file__; print(orjson.__file__)"
fi
echo "ok"
INNER

docker pull --quiet "$IMAGE" > /dev/null
docker run --rm --entrypoint sh -v "$OUT:/check:ro" "$IMAGE" /check/inside.sh 2>&1 | tee "$OUT/gates.log"
