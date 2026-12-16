#!/usr/bin/env bash
# Refresh generated_at, validate, then commit + push data/state if something changed.
# Never calls X. Never opens the linked sites.
set -euo pipefail
cd "$(dirname "$0")/.."
git config user.name zeichi126-dot
git config user.email 367127768+zeichi126-dot@users.noreply.github.com
python3 bin/ingest.py --rebuild
python3 bin/validate.py
# Pages files at the repo root (index.html, styles.css, app.js) are not part of
# the hourly commit, so a feed update cannot overwrite the viewing page.
git add data state status.json
if git diff --cached --quiet; then
  echo "nothing changed; not committing"
  exit 0
fi
git commit -q -m "feed update $(TZ=Asia/Tokyo date '+%Y-%m-%d %H:%M JST')"
git pull -q --rebase --autostash origin main 2>/dev/null || true
git push -q origin HEAD:main
echo "pushed $(git rev-parse --short HEAD)"
echo "feed: https://raw.githubusercontent.com/zeichi126-dot/chatsite-feed/main/data/chatsite-feed.json"
