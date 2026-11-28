#!/bin/bash
# Morning run: fetch -> cluster -> local model drafts -> macOS notification.
cd "$(dirname "$0")/.." || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
# pick up code fixes pushed from elsewhere (never blocks the run)
GIT_TERMINAL_PROMPT=0 timeout 60 git pull --rebase --autostash -q >> logs/daily.out 2>&1 || true
/usr/bin/env python3 -m pozitsia.daily >> logs/daily.out 2>&1
# Sunday: also draft the weekly research-institute analysis
if [ "$(date +%u)" = "7" ]; then
  /usr/bin/env python3 -m pozitsia.analysis >> logs/daily.out 2>&1
fi
