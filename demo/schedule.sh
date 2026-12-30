#!/bin/bash
# Runs demo/refresh.sh whenever the page is a week old. For the container; elsewhere cron does this.
set -euo pipefail
cd "$(dirname "$0")/.."
uv run pipeline migrate
while true; do
  # Judged by the page's age, so restarting the container does not ask the sources again.
  if [ -z "$(find output/site/index.html -mtime -7 2>/dev/null)" ]; then
    demo/refresh.sh || { echo "refresh failed, trying again in a day"; sleep 1d; }
  fi
  sleep 1h
done
