#!/usr/bin/env bash
# Writes a Markdown section to stdout listing the integrations made impossible to add in the image (strip.txt).
# Used by the build summary and the release notes. Run from the repository root.
set -euo pipefail
echo "## Integrations that cannot be added"
echo
echo "Removed from Add Integration and from discovery when the image is built (\`strip.txt\`); the files and libraries stay in the image. The image check confirms each domain is absent from the generated lists."
echo
grep -v '^\s*#' strip.txt | sed '/^\s*$/d' | while IFS= read -r line; do
  domain="$(printf '%s' "${line%%#*}" | tr -d '[:space:]')"
  reason="$(printf '%s' "$line" | sed -n 's/^[^#]*#[[:space:]]*//p')"
  echo "- \`$domain\`${reason:+: $reason}"
done
