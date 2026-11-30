#!/bin/bash
# ORION HUD launcher: opens the HUD as its own app window (no tabs, no address bar).
# It runs in its own browser profile so these switches always apply:
#   sound can play without a click, the page keeps running while hidden behind other windows,
#   and the microphone is allowed for this one window without a browser prompt.
# If the HUD is already open it is brought to the front instead of opening a second one
# (two HUDs would both listen).
PORT="${ORION_PORT:-8765}"
TOK=$(/usr/bin/python3 -c "import json,os;print(json.load(open(os.path.expanduser('~/.orion_keys.json')))['bridge_token'])" 2>/dev/null)
if [ -z "$TOK" ]; then echo "ORION: keys file missing"; exit 1; fi
URL="http://127.0.0.1:$PORT/?k=$TOK${ORION_HUD_HASH}"
PROFILE="$HOME/.orion_hud_profile"

if [ -n "$ORION_HUD_APP" ] && [ -d "/Applications/$ORION_HUD_APP.app" ]; then APP="$ORION_HUD_APP"
elif [ -f "$HOME/.orion_hud_app" ] && [ -d "/Applications/$(cat "$HOME/.orion_hud_app").app" ]; then APP="$(cat "$HOME/.orion_hud_app")"
elif [ -d "/Applications/Brave Browser.app" ]; then APP="Brave Browser"
elif [ -d "/Applications/Google Chrome.app" ]; then APP="Google Chrome"
else open "$URL"; exit 0; fi

if pgrep -f -- "--user-data-dir=$PROFILE" >/dev/null 2>&1; then
  PID=$(pgrep -f -- "--user-data-dir=$PROFILE" | head -1)
  /usr/bin/osascript -e "tell application \"System Events\" to set frontmost of (first process whose unix id is $PID) to true" >/dev/null 2>&1
  exit 0
fi

open -n -a "$APP" --args --app="$URL" --user-data-dir="$PROFILE" \
  --autoplay-policy=no-user-gesture-required --use-fake-ui-for-media-stream \
  --disable-background-timer-throttling --disable-renderer-backgrounding --disable-backgrounding-occluded-windows \
  --no-first-run --no-default-browser-check --disable-features=Translate --window-size=1100,780
