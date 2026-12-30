#!/bin/bash
# Fetches new data and builds the demo page in output/site. Only with --publish does it also put the page online.
# If the page cannot be built, the last good one stays and the exit code is not 0.
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"  # schedulers start with a short one

echo "=== $(date '+%Y-%m-%d %H:%M') refresh"
for fetch in "ingest --all" disruptions conflicts; do
  # A source that is down must not stop the rest: what is stored stays usable.
  uv run pipeline $fetch || echo "warning: 'pipeline $fetch' had failures, going on with the stored data"
done

mkdir -p output
new=$(mktemp -d output/site.XXXXXX)
trap 'rm -rf "$new"' EXIT
uv run python demo/export.py "$new"
chmod 755 "$new"  # mktemp makes it private, and a web server must be able to read it
rm -rf output/site
mv "$new" output/site
echo "=== $(date '+%Y-%m-%d %H:%M') built output/site"
if [ "${1:-}" = --publish ]; then demo/publish.sh; fi
