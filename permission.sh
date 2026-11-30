#!/bin/bash
# ============================================================
#  ORION PERMISSIONS v2 — honest macOS 26/27 edition
#
#  The v1 script tried to write the TCC database directly with
#  sqlite3. On modern macOS that is blocked by SIP, which is why
#  typing/clicks never worked. This version opens the correct
#  System Settings panes and tells you exactly what to toggle.
#  Takes about two minutes, once.
#
#  IMPORTANT: permissions must be granted to the app that
#  actually RUNS the bridge — that is orion.app (the Automator
#  wrapper) and, if you ever start the bridge from a terminal,
#  also Terminal itself.
# ============================================================
set -u

APP_PATH="$HOME/Desktop/orion/orion.app"
SELFTEST="http://127.0.0.1:8765/selftest"

echo "=============================================="
echo " ORION PERMISSIONS v2  (macOS 26/27)"
echo "=============================================="
echo ""
echo "  Bridge runs inside : $APP_PATH"
echo "  Bundle id          : com.apple.automator.orion"
echo ""
echo "  macOS must grant this app two permissions:"
echo "    1. ACCESSIBILITY      → typing, clicking, keystrokes, menus"
echo "    2. SCREEN RECORDING   → screenshots and vision"
echo ""
echo "  In each pane: click [ + ], choose orion.app"
echo "  (in the file picker: your home folder → Desktop → orion → orion.app),"
echo "  then toggle it ON."
echo "  If it is already listed, just toggle it ON."
echo ""

read -n 1 -s -r -p "  Press any key to open the ACCESSIBILITY pane…"
open "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"
sleep 1
echo ""
echo "  → Add + enable: orion.app"
echo ""

read -n 1 -s -r -p "  Press any key to open the SCREEN RECORDING pane…"
open "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"
sleep 1
echo ""
echo "  → Add + enable: orion.app"
echo ""

echo "=============================================="
echo "  Now RESTART ORION so the grants take effect"
echo "  (the installer does this for you at the end):"
echo "    bash ~/Desktop/orion/restart.sh"
echo ""
echo "  Then verify everything in one shot:"
echo "    curl -s -X POST $SELFTEST | python3 -m json.tool"
echo ""
echo "  …or just ask ORION:  \"run a self test\""
echo "=============================================="
