#!/bin/bash
# ============================================================
#  ORION SETUP — one-shot installer
#    1. sanity-checks python3 + the CoreGraphics engine
#    2. verifies ~/.orion_keys.json (chmod 600)
#    3. installs a login item so ORION starts automatically
#    4. hands you over to the permission guide
#  Safe to re-run any time.
# ============================================================
set -u
DIR="$HOME/Desktop/orion"
APPDIR="$DIR"
AGENT="$HOME/Library/LaunchAgents/com.orion.bridge.plist"

echo "=============================================="
echo " ORION SETUP"
echo "=============================================="
echo ""

# ── 1/4 environment ─────────────────────────────────────────
echo "── 1/4 · environment ──"
if ! command -v python3 >/dev/null 2>&1; then
  echo "  X python3 not found — install the Xcode command line tools first:"
  echo "    xcode-select --install"
  exit 1
fi
if python3 -c "import ctypes; ctypes.CDLL('/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics')" 2>/dev/null; then
  echo "  OK  python3 + CoreGraphics (real mouse/keyboard engine available)"
else
  echo "  X  CoreGraphics unreachable — the mouse engine will not work"
  exit 1
fi
# the launcher app, built here from orion_launcher.applescript (no prebuilt app in the download)
if [ ! -d "$APPDIR/orion.app" ]; then
  if /usr/bin/osacompile -o "$APPDIR/orion.app" "$APPDIR/orion_launcher.applescript" >/dev/null 2>&1; then
    PL="$APPDIR/orion.app/Contents/Info.plist"
    /usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier com.apple.automator.orion" "$PL" 2>/dev/null \
      || /usr/libexec/PlistBuddy -c "Add :CFBundleIdentifier string com.apple.automator.orion" "$PL"
    /usr/libexec/PlistBuddy -c "Set :LSUIElement true" "$PL" 2>/dev/null \
      || /usr/libexec/PlistBuddy -c "Add :LSUIElement bool true" "$PL"
    codesign -s - --force "$APPDIR/orion.app" 2>/dev/null
    echo "  OK  orion.app built (the launcher)"
  else
    echo "  X  could not build orion.app from orion_launcher.applescript"
    exit 1
  fi
fi

# ── 2/4 secrets ─────────────────────────────────────────────
echo ""
echo "── 2/4 · secrets ──"
if [ -f "$HOME/.orion_keys.json" ]; then
  chmod 600 "$HOME/.orion_keys.json"
  python3 - <<'PY'
import json, os
p = os.path.expanduser('~/.orion_keys.json')
d = json.load(open(p))
k = d.get('keys', {})
have = [n for n, v in k.items() if v]
print('  OK  keys file present (owner-only)')
PY
else
  echo "  ..  no keys file yet — the bridge creates one with a fresh"
  echo "      random auth value on first run."
fi

# ── 3/4 autostart ───────────────────────────────────────────
echo ""
echo "── 3/4 · autostart at login ──"
mkdir -p "$HOME/Library/LaunchAgents"
cat > "$AGENT" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>com.orion.bridge</string>
    <key>ProgramArguments</key>
    <array>
        <string>/usr/bin/open</string>
        <string>-a</string>
        <string>$APPDIR/orion.app</string>
    </array>
    <key>RunAtLoad</key><true/>
    <key>ThrottleInterval</key><integer>30</integer>
</dict>
</plist>
PLIST
launchctl unload "$AGENT" 2>/dev/null
if launchctl load "$AGENT" 2>/dev/null; then
  echo "  OK  login item installed — ORION opens automatically at login"
  echo "      (disable any time:  launchctl unload $AGENT)"
else
  echo "  !!  could not load the login item — you can still open orion.app manually"
fi

# watchdog: if the bridge ever goes down, revive it within a minute.
# IMPORTANT: the script is copied OUT of the Desktop — launchd cannot read
# Desktop paths (macOS TCC), so the plist must point at Application Support.
WAGENT="$HOME/Library/LaunchAgents/com.orion.watchdog.plist"
WSCRIPT_DIR="$HOME/Library/Application Support/orion"
mkdir -p "$WSCRIPT_DIR"
cp "$APPDIR/watchdog.sh" "$WSCRIPT_DIR/watchdog.sh" 2>/dev/null
chmod +x "$WSCRIPT_DIR/watchdog.sh" 2>/dev/null || true
cat > "$WAGENT" <<WPLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>com.orion.watchdog</string>
    <key>ProgramArguments</key>
    <array>
        <string>/bin/bash</string>
        <string>$WSCRIPT_DIR/watchdog.sh</string>
    </array>
    <key>RunAtLoad</key><true/>
    <key>StartInterval</key><integer>60</integer>
</dict>
</plist>
WPLIST
launchctl unload "$WAGENT" 2>/dev/null
if launchctl load "$WAGENT" 2>/dev/null; then
  echo "  OK  watchdog installed — checks the bridge every 60s and revives it"
  echo "      (disable any time:  launchctl unload $WAGENT)"
fi

# menu-bar control app (Talk / Look at screen / Stop / toggles)
MBBIN="$HOME/Library/Application Support/orion/orion-status"
if [ -f "$APPDIR/orion-status" ]; then
  cp "$APPDIR/orion-status" "$MBBIN" 2>/dev/null
elif [ -f "$APPDIR/orion_status.swift" ] && xcrun --find swiftc >/dev/null 2>&1; then
  xcrun swiftc -O "$APPDIR/orion_status.swift" -o "$MBBIN" 2>/dev/null
fi
if [ -f "$MBBIN" ]; then
  chmod 755 "$MBBIN"
  MAGENT="$HOME/Library/LaunchAgents/com.orion.menubar.plist"
  cat > "$MAGENT" <<MPLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>com.orion.menubar</string>
    <key>ProgramArguments</key>
    <array>
        <string>$MBBIN</string>
    </array>
    <key>RunAtLoad</key><true/>
</dict>
</plist>
MPLIST
  launchctl unload "$MAGENT" 2>/dev/null
  if launchctl load "$MAGENT" 2>/dev/null; then
    echo "  OK  menu-bar app installed — look for the ORION antenna icon in your menu bar"
  fi
else
  echo "  ..  menu-bar app skipped (binary missing and swiftc unavailable)"
fi

# chromeless ORION window launcher (app-mode window, no browser UI)
if [ -f "$APPDIR/orion_hud.sh" ]; then
  cp "$APPDIR/orion_hud.sh" "$HOME/Library/Application Support/orion/orion_hud.sh" 2>/dev/null
  chmod 755 "$HOME/Library/Application Support/orion/orion_hud.sh" 2>/dev/null
  echo "  OK  chromeless ORION window launcher installed"
fi

# ── 4/4 permissions ─────────────────────────────────────────
echo ""
echo "── 4/4 · permissions ──"
echo "  Launching the permission guide (two toggles, ~2 minutes)…"
echo ""
chmod +x "$DIR/permission.sh" 2>/dev/null || true
bash "$DIR/permission.sh"

echo ""
echo "=============================================="
echo " REMINDERS"
echo "  · start ORION any time by opening orion.app"
echo "  · health check:   curl -s -X POST http://127.0.0.1:8765/selftest"
echo "  · ORION's secrets live in ~/.orion_keys.json (owner-only)"
echo "=============================================="
