#!/usr/bin/env bash
# Prepare the Docker build inputs from the fork's LTS branch, relative to the official base tag:
#   build/overlay/homeassistant/...  files under homeassistant/ that differ (added or modified)
#   build/libs.txt                   library pins the requirements files changed
# Environment: FORK_URL (default https://github.com/wmandra/core.git), UPSTREAM_URL, BASE (default: BASE_TAG),
# FORK_BRANCH (default lts/<year>.<month>), BUILD (default ./build). Run from the repository root.
set -euo pipefail

FORK_URL="${FORK_URL:-https://github.com/wmandra/core.git}"
UPSTREAM_URL="${UPSTREAM_URL:-https://github.com/home-assistant/core}"
BASE="${BASE:-$(head -n1 BASE_TAG)}"
FORK_BRANCH="${FORK_BRANCH:-lts/$(echo "$BASE" | cut -d. -f1,2)}"
ROOT="$PWD"
BUILD="${BUILD:-$PWD/build}"
WORK="$(mktemp -d)"

git clone --quiet --filter=blob:none --no-checkout --depth=1 --branch "$FORK_BRANCH" "$FORK_URL" "$WORK"
cd "$WORK"
git remote add upstream "$UPSTREAM_URL"
git fetch --quiet --filter=blob:none --depth=1 upstream "refs/tags/$BASE:refs/tags/$BASE"
FORK_SHA="$(git rev-parse HEAD)"
echo "fork $FORK_BRANCH at $FORK_SHA, base $BASE"
# Enough history (commits only, no file contents) to list what the fork has on top of the base, for the patch notes.
git fetch --quiet --filter=blob:none --depth=300 origin "$FORK_BRANCH"
git fetch --quiet --filter=blob:none --depth=300 upstream "refs/tags/$BASE:refs/tags/$BASE"

rm -rf "$BUILD"; mkdir -p "$BUILD/overlay"
git diff --name-only --diff-filter=D "$BASE" HEAD -- homeassistant/ | sed 's/^/WARNING deleted in the fork, not removed in the image: /' >&2
git diff --name-only --diff-filter=AM "$BASE" HEAD -- homeassistant/ | while IFS= read -r f; do
  mkdir -p "$BUILD/overlay/$(dirname "$f")"
  git show "HEAD:$f" > "$BUILD/overlay/$f"
  echo "overlay $f"
done

git diff -U0 "$BASE" HEAD -- requirements.txt requirements_all.txt \
  | python3 -c '
import re, sys
pins = set()
for line in sys.stdin:
    m = re.match(r"^\+([A-Za-z0-9_.\-]+(?:\[[^\]]*\])?==[^\s;#]+)", line)
    if m:
        pins.add(m.group(1))
print("".join(p + "\n" for p in sorted(pins)), end="")
' > "$BUILD/libs.txt"
echo "libs:"; cat "$BUILD/libs.txt"
echo "$FORK_SHA" > "$BUILD/FORK_SHA"
git log -1 --format="%h %cs %s" HEAD > "$BUILD/FORK_TIP"
git log --no-merges --reverse --format="%h%x09%s" "$BASE..HEAD" > "$BUILD/CHANGES.tsv"
cp "$ROOT/scripts/sync_metadata.py" "$BUILD/sync_metadata.py"
cp "$ROOT/scripts/patch_frontend.py" "$BUILD/patch_frontend.py"
cp "$ROOT/scripts/strip_integrations.py" "$BUILD/strip_integrations.py"
cp "$ROOT/scripts/disable_discovery.py" "$BUILD/disable_discovery.py"
cp "$ROOT/strip.txt" "$BUILD/strip.txt"
