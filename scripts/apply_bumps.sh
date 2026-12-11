#!/usr/bin/env bash
# Apply the library bumps for the watch list to a branch of the fork and open a pull request.
#
# Environment:
#   FORK_URL      clone URL of the fork (with a token in it when run in CI), for example https://github.com/wmandra/core
#   GH_TOKEN      token for gh (CI: the fork token); only needed when DRY_RUN=false
#   UPSTREAM_URL  default https://github.com/home-assistant/core
#   BASE          base tag; default: first line of BASE_TAG
#   TARGET        target tag or "latest" (default)
#   FORK_BRANCH   the LTS branch; default lts/<year>.<month> of the base
#   DRY_RUN       true (default): apply on the runner only; false: push the branch and open or update the pull request
# Run from the root of this repository.
set -euo pipefail

: "${FORK_URL:?set FORK_URL}"
UPSTREAM_URL="${UPSTREAM_URL:-https://github.com/home-assistant/core}"
BASE="${BASE:-$(head -n1 BASE_TAG)}"
TARGET="${TARGET:-latest}"
DRY_RUN="${DRY_RUN:-true}"
FORK_BRANCH="${FORK_BRANCH:-lts/$(echo "$BASE" | cut -d. -f1,2)}"
ROOT="$(pwd)"
WORK="${WORK:-$ROOT/fork-work}"
OUT="${OUT:-$ROOT/report}"

rm -rf "$WORK"
git clone --quiet --filter=blob:none --no-checkout --depth=1 --branch "$FORK_BRANCH" "$FORK_URL" "$WORK"
cd "$WORK"
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git remote add upstream "$UPSTREAM_URL"

if [ "$TARGET" = latest ]; then
  TARGET=$(git ls-remote --tags --refs upstream '20*' | sed 's|.*refs/tags/||' \
    | grep -E '^[0-9]{4}\.[0-9]+\.[0-9]+$' | sort -V | tail -n1)
fi
echo "base=$BASE target=$TARGET branch=$FORK_BRANCH dry_run=$DRY_RUN"

# Upstream history for the base and the target (commits and trees only). 60 days before the base tag
# covers the point where its release branch left dev.
git fetch --quiet --filter=blob:none --depth=1 upstream "refs/tags/$BASE:refs/tags/$BASE"
SINCE=$(date -d "$(git log -1 --format=%cs "$BASE") -60 days" +%F)
git fetch --quiet --filter=blob:none --shallow-since="$SINCE" upstream \
  "refs/tags/$BASE:refs/tags/$BASE" "refs/tags/$TARGET:refs/tags/$TARGET"
git fetch --quiet --filter=blob:none --shallow-since="$SINCE" origin "$FORK_BRANCH"

# A working tree with only the watched integrations, enough to cherry-pick their manifests and tests.
DIRS=$(python3 - "$ROOT/watchlist.txt" <<'PY'
import sys
for line in open(sys.argv[1]):
    d = line.split("#", 1)[0].strip()
    if d:
        print(f"homeassistant/components/{d}")
        print(f"tests/components/{d}")
PY
)
git sparse-checkout init --cone
# shellcheck disable=SC2086
git sparse-checkout set $DIRS
BRANCH="bumps/$TARGET"
git checkout --quiet -B "$BRANCH" "origin/$FORK_BRANCH"

python3 "$ROOT/scripts/lts_bumps.py" --repo . --base "$BASE" --target "$TARGET" \
  --watchlist "$ROOT/watchlist.txt" --applied-ref HEAD --apply --out "$OUT"

APPLIED=$(python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(sum(1 for e in d['entries'] if e.get('applied')=='ok'))" "$OUT/report.json")
echo "applied=$APPLIED"
if [ "$APPLIED" = 0 ]; then
  echo "Nothing new to apply."
  exit 0
fi
git log --oneline "origin/$FORK_BRANCH..HEAD"

if [ "$DRY_RUN" != false ]; then
  echo "Dry run: nothing pushed."
  exit 0
fi

FORK_REPO=$(echo "$FORK_URL" | sed -E 's|.*github.com[/:]||; s|\.git$||')
git push --force origin "$BRANCH"
TITLE="Library bumps for the watched integrations, up to $TARGET"
if [ "$(gh pr list --repo "$FORK_REPO" --head "$BRANCH" --base "$FORK_BRANCH" --state open --json number --jq length)" = 0 ]; then
  gh pr create --repo "$FORK_REPO" --base "$FORK_BRANCH" --head "$BRANCH" --title "$TITLE" --body-file "$OUT/report.md"
else
  gh pr edit "$BRANCH" --repo "$FORK_REPO" --title "$TITLE" --body-file "$OUT/report.md"
fi
