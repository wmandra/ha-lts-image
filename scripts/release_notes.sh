#!/usr/bin/env bash
# Writes the patch notes (Markdown) for one image to stdout.
# Usage: release_notes.sh BASE LABEL IMAGE_TAG [DIGEST]   (run from the repository root, after image_inputs.sh)
# Lists what the fork's LTS branch has on top of the official base release, from build/CHANGES.tsv (written by image_inputs.sh).
set -euo pipefail
BASE="${1:?base}"; LABEL="${2:?label}"; TAG="${3:?tag}"; DIGEST="${4:-}"
IMAGE="${IMAGE:-wmandra/ha-lts}"
echo "# $TAG"
echo
echo "Unofficial LTS-style image: official Home Assistant **$BASE** plus library bumps up to upstream **$LABEL**, and curated backports. Not affiliated with or endorsed by the Open Home Foundation."
echo
echo "- Image: \`$IMAGE:$TAG\` (also \`$IMAGE:$BASE-LTS-latest\`)"
[ -n "$DIGEST" ] && echo "- Digest: \`$DIGEST\`"
echo "- Built: $(date -u +%F)"
echo "- Fork tip: \`$(cat build/FORK_TIP)\`"
echo "- Fork commit: \`$(cat build/FORK_SHA)\`"
echo "- Reported version: \`$BASE.$(printf '%04d%02d%02d' $(echo "$LABEL" | tr . ' '))\`"
echo
echo "## Changes on top of $BASE"
echo
while IFS=$'\t' read -r sha subject; do
  pr="$(printf '%s' "$subject" | sed -n 's/.*(#\([0-9]\{4,\}\))$/\1/p')"
  if [ -n "$pr" ]; then echo "- ${subject% (#$pr)} — [upstream #$pr](https://github.com/home-assistant/core/pull/$pr)"
  else echo "- $subject (\`$sha\`)"; fi
done < build/CHANGES.tsv
echo
scripts/stripped_section.sh
echo
echo "## Installed library pins"
echo
echo '```'; cat build/libs.txt; echo '```'
echo
echo "Rollback: point the compose file at an earlier \`-r<N>\` tag."
