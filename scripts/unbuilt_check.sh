#!/usr/bin/env bash
# Prints "yes" when the fork's LTS branch has moved since the last pushed image was built (or when no earlier image
# can be found), otherwise "no". Used by the Release workflow when Apply bumps found nothing new, so changes that were
# merged on the fork earlier (a backport merged by hand, say) still get built.
# The last build is read from the newest GitHub Release of this repository: its notes carry "Fork commit: `<sha>`"
# (since 2026-12-19) or, for older releases, "Fork tip: `<abbreviated sha> ...`".
# Environment: GH_TOKEN (gh), GITHUB_REPOSITORY (default wmandra/ha-lts-image), FORK_URL, BASE, FORK_BRANCH.
set -euo pipefail

REPO="${GITHUB_REPOSITORY:-wmandra/ha-lts-image}"
FORK_URL="${FORK_URL:-https://github.com/wmandra/core.git}"
BASE="${BASE:-$(head -n1 BASE_TAG)}"
FORK_BRANCH="${FORK_BRANCH:-lts/$(echo "$BASE" | cut -d. -f1,2)}"

TIP="$(git ls-remote "$FORK_URL" "refs/heads/$FORK_BRANCH" | cut -f1)"
if [ -z "$TIP" ]; then
  echo "::error::cannot read the tip of $FORK_BRANCH on the fork" >&2
  exit 1
fi

# Newest release made by a pushed image build (tag contains -LTS-), newest first.
BODY="$(gh api "repos/$REPO/releases?per_page=30" \
  --jq '[.[] | select(.tag_name | test("-LTS-"))][0].body // empty')"

BUILT=""
if [ -n "$BODY" ]; then
  BUILT="$(printf '%s\n' "$BODY" | sed -n 's/.*Fork commit: `\([0-9a-f]\{40\}\)`.*/\1/p' | head -n1)"
  [ -n "$BUILT" ] || BUILT="$(printf '%s\n' "$BODY" | sed -n 's/.*Fork tip: `\([0-9a-f]\{7,40\}\) .*/\1/p' | head -n1)"
fi

echo "fork $FORK_BRANCH tip: $TIP" >&2
echo "last built fork commit: ${BUILT:-unknown}" >&2
if [ -n "$BUILT" ] && [[ "$TIP" == "$BUILT"* ]]; then
  echo no
else
  echo yes
fi
