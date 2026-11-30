#!/bin/bash
# ORION watchdog — revives the bridge within a minute if it ever goes down.
# Runs every 60s from launchd (com.orion.watchdog). Safe to run manually too.
# Key detail: a lingering Automator stub must be cleared, otherwise macOS
# only "activates" orion.app without re-running its workflow (no bridge).
LOG="$HOME/.orion_watchdog.log"
if ! curl -s -m 4 http://127.0.0.1:8765/ping | grep -q 'true'; then
  echo "[$(date '+%F %T')] bridge DOWN — reviving" >> "$LOG"
  pkill -f "orion""bridge" 2>/dev/null
  pkill -f "orion.app/Contents/MacOS/Automator Appli""cation Stub" 2>/dev/null
  sleep 2
  out=$(/usr/bin/open -b com.apple.automator.orion 2>&1); rc=$?
  if [ "$rc" -ne 0 ]; then
    out=$(/usr/bin/open -a "$HOME/Desktop/orion/orion.app" 2>&1); rc=$?
  fi
  echo "[$(date '+%F %T')] relaunched rc=$rc ${out:+| $out}" >> "$LOG"
  /usr/bin/logger -t orion-watchdog "bridge revive attempt rc=$rc"
else
  echo "[$(date '+%F %T')] bridge OK" >> "$LOG"
fi
tail -n 200 "$LOG" > "$LOG.tmp" 2>/dev/null && mv "$LOG.tmp" "$LOG" 2>/dev/null
exit 0
