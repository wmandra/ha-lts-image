#!/usr/bin/env bash
# Checks on a built image: pip check, core imports, the orjson shim, every module of the watched integrations,
# and a start with an empty config (waits for the web server). Usage: check_image.sh IMAGE
# Run from the repository root; needs docker and build/libs.txt from image_inputs.sh.
set -euo pipefail
IMAGE="${1:?usage: check_image.sh IMAGE}"
ROOT="$(pwd)"
TMP="$(mktemp -d)"
grep -v '^\s*#' watchlist.txt | sed '/^\s*$/d' > "$TMP/domains.txt"
cp scripts/walk_imports.py "$TMP/"
cp build/libs.txt "$TMP/libs.txt"
cat > "$TMP/inside.sh" <<'INNER'
set -eu
echo "== pip check"; pip check
echo "== core imports"
python3 -c "import homeassistant.util.json, homeassistant.helpers.json, homeassistant.components.http"
if grep -q '^meteorjson-orjson==' /check/libs.txt; then
  python3 -c "import orjson; assert 'meteorjson' in orjson.__file__, orjson.__file__; print('orjson ->', orjson.__file__)"
fi
echo "== watched integrations import"
python3 /check/walk_imports.py /check/domains.txt
echo "== installed library versions"
while IFS= read -r pin; do
  name="${pin%%==*}"; want="${pin##*==}"
  have="$(pip show "${name%%[*}" 2>/dev/null | sed -n 's/^Version: //p')"
  echo "$name want $want have ${have:-missing}"
  [ "$have" = "$want" ] || { echo "VERSION MISMATCH for $name"; exit 1; }
done < /check/libs.txt
INNER
docker run --rm --entrypoint sh -v "$TMP:/check:ro" "$IMAGE" /check/inside.sh

echo "== start with an empty config"
CID="$(docker run -d -p 18123:8123 -v "$(mktemp -d):/config" "$IMAGE")"
trap 'docker logs --tail 40 "$CID" 2>&1 | tail -n 40; docker rm -f "$CID" >/dev/null' EXIT
for i in $(seq 1 60); do
  code="$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:18123/ || true)"
  if [ "$code" = 200 ]; then echo "web server answered after about $((i*5)) s"; exit 0; fi
  sleep 5
done
echo "the web server did not answer within 300 s"; exit 1
