#!/bin/bash
# One-time setup on the Mac: schedules a run every 4 hours (06:30-22:30) and keeps the
# approval screen (http://localhost:8765) always running. Safe to run again.
set -e
DIR="$(cd "$(dirname "$0")/.." && pwd)"
AGENTS="$HOME/Library/LaunchAgents"
mkdir -p "$AGENTS" "$DIR/logs"
chmod +x "$DIR/scripts/"*.sh
PY="$(command -v python3)"

cat > "$AGENTS/il.pozitsia.daily.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>il.pozitsia.daily</string>
  <key>ProgramArguments</key><array><string>/bin/bash</string><string>$DIR/scripts/run_daily.sh</string></array>
  <key>StartCalendarInterval</key><array><dict><key>Hour</key><integer>6</integer><key>Minute</key><integer>30</integer></dict><dict><key>Hour</key><integer>10</integer><key>Minute</key><integer>30</integer></dict><dict><key>Hour</key><integer>14</integer><key>Minute</key><integer>30</integer></dict><dict><key>Hour</key><integer>18</integer><key>Minute</key><integer>30</integer></dict><dict><key>Hour</key><integer>22</integer><key>Minute</key><integer>30</integer></dict></array>
  <key>StandardErrorPath</key><string>$DIR/logs/launchd-daily.err</string>
</dict></plist>
PLIST

cat > "$AGENTS/il.pozitsia.review.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>il.pozitsia.review</string>
  <key>ProgramArguments</key><array><string>$PY</string><string>-m</string><string>pozitsia.review</string></array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardErrorPath</key><string>$DIR/logs/launchd-review.err</string>
</dict></plist>
PLIST

for a in daily review; do
  launchctl unload "$AGENTS/il.pozitsia.$a.plist" 2>/dev/null || true
  launchctl load "$AGENTS/il.pozitsia.$a.plist"
done
echo "OK. Runs at 06:30, 10:30, 14:30, 18:30, 22:30 (a missed run starts when the Mac wakes)."
echo "Stories publish automatically. Drafts that fail the quality checks wait at http://localhost:8765"
