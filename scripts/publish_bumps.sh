#!/usr/bin/env bash
# Push the branch that apply_bumps.sh prepared, open or update the pull request on the fork, and merge it
# when the gates passed and AUTO_MERGE=true.
# Environment: FORK_URL, GH_TOKEN, OUT (default ./report), GATES (passed to the pull request text: success,
# failure or skipped), AUTO_MERGE (true or false), DRY_RUN (true: push nothing).
set -euo pipefail

: "${FORK_URL:?set FORK_URL}"
OUT="${OUT:-$PWD/report}"
GATES="${GATES:-skipped}"
AUTO_MERGE="${AUTO_MERGE:-false}"
DRY_RUN="${DRY_RUN:-true}"
# shellcheck disable=SC1091
. "$OUT/run.env"

# Tell the workflow what happened (state: nothing, dryrun, merged or open) and which release the bumps come from
emit() { if [ -n "${GITHUB_OUTPUT:-}" ]; then printf 'state=%s\ntarget=%s\n' "$1" "$TARGET" >> "$GITHUB_OUTPUT"; fi; echo "state=$1"; }

if [ "$APPLIED" = 0 ]; then echo "Nothing new to apply."; emit nothing; exit 0; fi
if [ "$DRY_RUN" != false ]; then echo "Dry run: nothing pushed (gates: $GATES)."; emit dryrun; exit 0; fi

FORK_REPO=$(echo "$FORK_URL" | sed -E 's|.*github.com[/:]||; s|\.git$||')
{
  cat "$OUT/report.md"
  echo
  echo "## Checks"
  echo
  echo "Gates: **$GATES**."
  if [ -f "$OUT/gates.log" ]; then echo; echo '```'; tail -n 40 "$OUT/gates.log"; echo '```'; fi
} > "$OUT/pr_body.md"

cd "$WORK"
git push --force origin "$BRANCH"
TITLE="Library bumps for the watched integrations, up to $TARGET"
if [ "$(gh pr list --repo "$FORK_REPO" --head "$BRANCH" --base "$FORK_BRANCH" --state open --json number --jq length)" = 0 ]; then
  gh pr create --repo "$FORK_REPO" --base "$FORK_BRANCH" --head "$BRANCH" --title "$TITLE" --body-file "$OUT/pr_body.md"
else
  gh pr edit "$BRANCH" --repo "$FORK_REPO" --title "$TITLE" --body-file "$OUT/pr_body.md"
fi

if [ "$AUTO_MERGE" = true ] && [ "$GATES" = success ]; then
  # Rebase-merge keeps one commit per upstream PR with its "(#number)" subject, which the next run relies on.
  for attempt in 1 2 3 4 5; do
    if gh pr merge "$BRANCH" --repo "$FORK_REPO" --rebase --delete-branch; then echo "Merged."; emit merged; exit 0; fi
    echo "Merge not possible yet (attempt $attempt), waiting"; sleep 10
  done
  echo "Could not merge; the pull request stays open for review."
else
  echo "Not merging (auto_merge=$AUTO_MERGE, gates=$GATES): the pull request stays open for review."
fi
emit open
