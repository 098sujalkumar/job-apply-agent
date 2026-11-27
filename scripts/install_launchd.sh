#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_BIN="$PROJECT_DIR/.venv/bin/job-agent"
PLIST_PATH="$HOME/Library/LaunchAgents/com.sujalkumar.job-apply-agent.plist"
LOG_DIR="$PROJECT_DIR/data/logs"

HOUR="${1:-9}"
MINUTE="${2:-0}"

if [[ ! -x "$VENV_BIN" ]]; then
  echo "Error: $VENV_BIN not found. Create the venv and install the package first."
  exit 1
fi

mkdir -p "$HOME/Library/LaunchAgents" "$LOG_DIR"

cat > "$PLIST_PATH" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.sujalkumar.job-apply-agent</string>
  <key>ProgramArguments</key>
  <array>
    <string>$VENV_BIN</string>
    <string>--root</string>
    <string>$PROJECT_DIR</string>
    <string>run-daily</string>
  </array>
  <key>WorkingDirectory</key>
  <string>$PROJECT_DIR</string>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key>
    <integer>$HOUR</integer>
    <key>Minute</key>
    <integer>$MINUTE</integer>
  </dict>
  <key>StandardOutPath</key>
  <string>$LOG_DIR/daily.out.log</string>
  <key>StandardErrorPath</key>
  <string>$LOG_DIR/daily.err.log</string>
</dict>
</plist>
EOF

launchctl unload "$PLIST_PATH" 2>/dev/null || true
launchctl load "$PLIST_PATH"
echo "Installed daily LaunchAgent at $PLIST_PATH (runs daily at $(printf '%02d:%02d' "$HOUR" "$MINUTE"))."
echo "Logs: $LOG_DIR/daily.out.log"
