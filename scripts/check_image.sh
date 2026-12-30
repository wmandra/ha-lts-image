#!/usr/bin/env bash
# Checks on a built image: pip check, core imports, the orjson shim, every module of the watched integrations,
# and a start with a minimal config (waits for the web server; on failure the same test runs on the official image as a control). Usage: check_image.sh IMAGE
# Run from the repository root; needs docker and build/libs.txt from image_inputs.sh.
set -euo pipefail
IMAGE="${1:?usage: check_image.sh IMAGE}"
ROOT="$(pwd)"
TMP="$(mktemp -d)"
grep -v '^\s*#' watchlist.txt | sed '/^\s*$/d' > "$TMP/domains.txt"
cp scripts/walk_imports.py "$TMP/"
cp build/libs.txt "$TMP/libs.txt"
grep -v '^\s*#' strip.txt | sed 's/#.*//; s/[[:space:]]//g; /^$/d' > "$TMP/stripped.txt"
cat > "$TMP/inside.sh" <<'INNER'
set -eu
echo "== pip check"; pip check
echo "== core imports"
python3 -c "import homeassistant.util.json, homeassistant.helpers.json, homeassistant.components.http"
if grep -q '^meteorjson-orjson==' /check/libs.txt; then
  python3 -c "import orjson; assert 'meteorjson' in orjson.__file__, orjson.__file__; print('orjson ->', orjson.__file__)"
fi
echo "== version"
python3 - <<PY
from awesomeversion import AwesomeVersion, AwesomeVersionStrategy
from homeassistant.const import __version__ as v
print("version:", v)
AwesomeVersion(v, ensure_strategy=AwesomeVersionStrategy.CALVER)  # what homeassistant_alerts does
if "$EXPECT_VERSION" and v != "$EXPECT_VERSION":
    raise SystemExit(f"expected version $EXPECT_VERSION, got {v}")
PY
echo "== frontend patch"
python3 - <<PY
import glob, hass_frontend, os
d = os.path.join(os.path.dirname(hass_frontend.__file__), "frontend_latest")
hits = [f for f in glob.glob(d + "/*.js") if 'name:"lts_notes"' in open(f, encoding="utf-8").read()]
print("About page entry in:", [os.path.basename(f) for f in hits])
assert hits, "LTS patch notes entry missing from the frontend bundle"
PY
echo "== watched integrations import"
python3 /check/walk_imports.py /check/domains.txt
echo "== stripped integrations (strip.txt)"
python3 - <<PY
import re
from pathlib import Path
import homeassistant
from homeassistant.generated import application_credentials, config_flows, dhcp
domains = [d for d in Path("/check/stripped.txt").read_text().split() if d]
assert domains, "strip.txt lists nothing"
flows = set(config_flows.FLOWS["integration"]) | set(config_flows.FLOWS["helper"])
generated = Path(homeassistant.__file__).parent / "generated"
for d in domains:
    assert d not in flows, f"{d} is still in the config flows list"
    assert d not in application_credentials.APPLICATION_CREDENTIALS, f"{d} still has application credentials"
    assert all(m["domain"] != d for m in dhcp.DHCP), f"{d} still has DHCP matchers"
    for f in generated.glob("*.py"):
        assert not re.search(rf'"{d}"', f.read_text()), f"{d} still appears in {f.name}"
    assert not re.search(rf'"{d}":', (generated / "integrations.json").read_text()), f"{d} still in integrations.json (Add Integration)"
    print(d, "absent from the generated files")
PY
echo "== discovery is off"
python3 - <<PY
import logging
from unittest.mock import MagicMock
from homeassistant.helpers import discovery_flow
from homeassistant.core import CoreState
src = open(discovery_flow.__file__).read()
assert "# LTS image: discovery is disabled" in src, "discovery_flow.py is not patched"
for source in ("zeroconf", "ssdp", "dhcp", "usb", "bluetooth", "mqtt"):
    hass = MagicMock()
    hass.data = {}
    hass.state = CoreState.running
    hass.is_stopping = False
    hass.config_entries.flow.async_has_matching_discovery_flow.return_value = False
    assert discovery_flow.async_create_flow(hass, "hue", {"source": source}, {}) is None
    assert not hass.async_create_background_task.called, f"a {source} discovery flow was started"
    assert not hass.data, f"a dispatcher was created for {source}"
print("discovery flows are dropped")
PY
echo "== installed library versions"
while IFS= read -r pin; do
  name="${pin%%==*}"; want="${pin##*==}"
  have="$(pip show "${name%%[*}" 2>/dev/null | sed -n 's/^Version: //p')"
  echo "$name want $want have ${have:-missing}"
  [ "$have" = "$want" ] || { echo "VERSION MISMATCH for $name"; exit 1; }
done < /check/libs.txt
INNER
docker run --rm -e EXPECT_VERSION="${EXPECT_VERSION:-}" --entrypoint sh -v "$TMP:/check:ro" "$IMAGE" /check/inside.sh

# Start with a minimal config (the web server and info logging only) and wait for any HTTP answer.
start_test() {
  local image="$1" cfg cid code
  cfg="$(mktemp -d)"
  printf 'http:\nlogger:\n  default: info\n' > "$cfg/configuration.yaml"
  cid="$(docker run -d -p 18123:8123 -v "$cfg:/config" "$image")"
  for i in $(seq 1 60); do
    code="$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:18123/api/ || true)"
    if [ "$code" != 000 ] && [ -n "$code" ]; then
      echo "web server answered ($code) after about $((i*5)) s"
      docker rm -f "$cid" > /dev/null; return 0
    fi
    sleep 5
  done
  echo "the web server did not answer within 300 s; container state and the end of its log:"
  docker ps -a --filter "id=$cid" --format '{{.Status}}'
  docker logs --tail 80 "$cid" 2>&1 | tail -n 80
  docker rm -f "$cid" > /dev/null
  return 1
}

echo "== start with a minimal config: $IMAGE"
if start_test "$IMAGE"; then exit 0; fi
BASE_IMAGE="homeassistant/home-assistant:$(head -n1 BASE_TAG)"
echo "== control: the same start test on the official $BASE_IMAGE"
if start_test "$BASE_IMAGE"; then echo "the official image starts but ours does not"; else echo "the official image does not start in this environment either: the test, not the image, is the problem"; fi
exit 1
