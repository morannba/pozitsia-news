#!/bin/bash
# Scheduled run (every 4 hours): fetch -> cluster -> local model drafts -> macOS notification.
cd "$(dirname "$0")/.." || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
# only one run at a time: if the previous run is still going, skip this one
LOCK=logs/run.lock
if ! mkdir "$LOCK" 2>/dev/null; then
  if [ -n "$(find "$LOCK" -maxdepth 0 -mmin +240 2>/dev/null)" ]; then rm -rf "$LOCK"; mkdir "$LOCK"; else
    echo "[$(date '+%F %T')] run: previous run still going, skipping" >> logs/daily.out; exit 0; fi
fi
trap 'rm -rf "$LOCK"' EXIT
# pick up code fixes pushed from elsewhere (never blocks the run)
# a run that died mid-rebase leaves the repo stuck: clear it first
if [ -d .git/rebase-merge ] || [ -d .git/rebase-apply ]; then git rebase --abort >> logs/daily.out 2>&1; fi
GIT_TERMINAL_PROMPT=0 git pull --rebase --autostash -X theirs -q >> logs/daily.out 2>&1 || { git rebase --abort >/dev/null 2>&1; true; }
[ -f data/verify_selftest.json ] || /usr/bin/env python3 -m pozitsia.verify --selftest >> logs/daily.out 2>&1
/usr/bin/env python3 -m pozitsia.daily >> logs/daily.out 2>&1
# Sunday: also draft the weekly research-institute analysis
if [ "$(date +%u)" = "7" ] && [ "$(date +%H)" -lt 10 ]; then
  /usr/bin/env python3 -m pozitsia.analysis >> logs/daily.out 2>&1
fi
# X: post the strongest new story (only if ~/.pozitsia/x_keys.json exists; max 3 a day)
/usr/bin/env python3 -m pozitsia.xpost >> logs/daily.out 2>&1
