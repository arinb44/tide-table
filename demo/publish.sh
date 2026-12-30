#!/bin/bash
# Puts the page in output/site online: commits it to the branch gh-pages of this repository and pushes.
# Files that only exist there, such as CNAME for an own domain, stay.
set -euo pipefail
cd "$(dirname "$0")/.."
site=$PWD/output/site
[ -s "$site/index.html" ] && [ -s "$site/data.json" ] && [ -s "$site/map.json" ] || { echo "output/site is not complete: run demo/refresh.sh first" >&2; exit 1; }

export GIT_TERMINAL_PROMPT=0  # a scheduled job must fail, not wait for a password
pages=$(mktemp -d)
trap 'rm -rf "$pages"' EXIT
git clone --quiet --depth 1 --branch gh-pages "$(git remote get-url origin)" "$pages"
cp "$site"/* "$pages"/
cd "$pages"
git add --all
if git diff --cached --quiet; then
  echo "nothing new to publish"
else
  git -c user.name="Tide Table refresh" -c user.email="refresh@localhost" commit --quiet -m "Refresh the demo"
  git push --quiet origin gh-pages
  echo "published to gh-pages"
fi
