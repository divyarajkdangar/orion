#!/bin/bash
# ============================================================
#  ORION — one-click installer for a NEW Mac (e.g. Mac mini)
#  Double-click this file (or: bash "~/Desktop/orion/Install ORION.command").
#  Installs everything ORION needs, then sets it up:
#    1. puts the folder at ~/Desktop/orion (the launcher expects it there)
#    2. Xcode Command Line Tools  (python3, swiftc)
#    3. Homebrew + Node.js        (ORION's own browser)
#    4. Claude Code CLI + sign-in (the Claude brain and developer mode)
#    5. Playwright MCP + Chromium (ORION's browser)
#    6. Google Chrome if no Chrome/Brave (the HUD's voice input)
#    7. launcher, menu-bar app, login items, watchdog, permissions (setup.sh),
#       beast-mode code and voice engine (both optional)
#  Safe to run again at any time: finished steps are skipped.
# ============================================================
set -u
TARGET="$HOME/Desktop/orion"
SRC="$(cd "$(dirname "$0")" && pwd)"
PLAYWRIGHT_MCP="@playwright/mcp@0.0.83"
BROWSER_DIR="$HOME/.orion_claude/browser_mcp"

ok()   { echo "  OK  $*"; }
info() { echo "  ..  $*"; }
warn() { echo "  !!  $*"; }
step() { echo ""; echo "── $* ──"; }
ask()  { local a; read -r -p "  $1 [y/N] " a; case "$a" in [yY]*) return 0;; *) return 1;; esac; }
bye()  { read -r -p "  Press Enter to close." _; exit "${1:-0}"; }

if [ ! -t 0 ]; then
  ME="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
  echo "ORION's installer needs a person at the keyboard (Mac password, Claude sign-in, permission switches)."
  xattr -d com.apple.quarantine "$ME" 2>/dev/null
  chmod +x "$ME" 2>/dev/null
  if /usr/bin/open -a Terminal "$ME"; then
    echo "It is now running in a Terminal window: follow the steps there."
    exit 0
  fi
  echo "Could not open Terminal. Open Terminal yourself and run:  bash \"$ME\""
  exit 1
fi

echo "=============================================="
echo " ORION INSTALLER (new Mac)"
echo "=============================================="

# ── 1 · location ────────────────────────────────────────────
step "1/7 · folder location"
if [ "$SRC" != "$TARGET" ]; then
  if [ -e "$TARGET" ]; then
    warn "$TARGET already exists, and this installer is running from:"
    warn "  $SRC"
    warn "Move or rename the old ~/Desktop/orion, then run this again."
    bye 1
  fi
  mv "$SRC" "$TARGET" || { warn "could not move the folder to $TARGET"; bye 1; }
  ok "moved the ORION folder to $TARGET"
else
  ok "ORION is at $TARGET"
fi
DIR="$TARGET"
cd "$DIR" || bye 1
xattr -dr com.apple.quarantine "$DIR" 2>/dev/null   # files copied from another Mac are quarantined
chmod +x "$DIR"/*.sh "$DIR/orion-status" "$DIR/Install ORION.command" 2>/dev/null
ok "cleared download quarantine"

# ── 2 · command line tools ──────────────────────────────────
step "2/7 · Xcode Command Line Tools (python3, swiftc)"
if ! { xcode-select -p >/dev/null 2>&1 && /usr/bin/python3 -c "pass" >/dev/null 2>&1; }; then
  info "a macOS window asks to install the Command Line Tools: click Install and wait"
  xcode-select --install >/dev/null 2>&1
  until xcode-select -p >/dev/null 2>&1 && /usr/bin/python3 -c "pass" >/dev/null 2>&1; do sleep 10; done
fi
ok "installed ($(/usr/bin/python3 --version 2>&1))"

# ── 3 · homebrew + node ─────────────────────────────────────
step "3/7 · Homebrew and Node.js"
BREW=""
for p in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$p" ] && BREW="$p" && break; done
if [ -z "$BREW" ]; then
  info "installing Homebrew (it asks for your Mac password once)"
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
  for p in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$p" ] && BREW="$p" && break; done
fi
[ -n "$BREW" ] || { warn "Homebrew did not install; run this installer again."; bye 1; }
eval "$("$BREW" shellenv)"
ok "Homebrew ready"
if ! command -v node >/dev/null 2>&1; then "$BREW" install node; fi
command -v node >/dev/null 2>&1 && ok "Node.js $(node --version)" || warn "Node.js missing (ORION's own browser will be off)"

# ── 4 · claude code ─────────────────────────────────────────
step "4/7 · Claude Code (Claude brain + developer mode)"
CLAUDE=""
for p in "$HOME/.local/bin/claude" /opt/homebrew/bin/claude /usr/local/bin/claude; do [ -x "$p" ] && CLAUDE="$p" && break; done
if [ -z "$CLAUDE" ]; then
  info "installing Claude Code"
  curl -fsSL https://claude.ai/install.sh | bash
  [ -x "$HOME/.local/bin/claude" ] && CLAUDE="$HOME/.local/bin/claude"
fi
if [ -n "$CLAUDE" ]; then
  ok "Claude Code $("$CLAUDE" --version 2>/dev/null | head -1)"
  if ask "Sign in to Claude now? (needed once; type /exit after you are signed in)"; then
    "$CLAUDE"
  else
    info "later: run  ~/.local/bin/claude  once and sign in with your Claude account"
  fi
else
  warn "Claude Code did not install; ORION needs it, so run this installer again"
fi

# ── 5 · ORION's browser ─────────────────────────────────────
step "5/7 · ORION's own browser (Playwright MCP + Chromium)"
if command -v npm >/dev/null 2>&1; then
  mkdir -p "$BROWSER_DIR"
  if ( cd "$BROWSER_DIR" && { [ -f package.json ] || npm init -y >/dev/null; } \
       && npm install "$PLAYWRIGHT_MCP" --no-fund --no-audit >/dev/null \
       && ./node_modules/.bin/playwright install chromium ); then
    ok "Playwright MCP + Chromium ready"
  else
    warn "browser setup failed; run this installer again later"
  fi
else
  warn "npm missing, skipped"
fi

# ── 6 · chrome for voice ────────────────────────────────────
step "6/7 · browser for the HUD (voice input needs Chrome or Brave)"
if [ -d "/Applications/Google Chrome.app" ] || [ -d "/Applications/Brave Browser.app" ]; then
  ok "Chrome/Brave found"
elif "$BREW" install --cask google-chrome; then
  ok "Google Chrome installed"
else
  warn "Chrome failed to install; install it by hand"
fi

# ── 7 · ORION setup ─────────────────────────────────────────
step "7/7 · launcher, menu-bar app, login items, permissions"
# rebuild the menu-bar app for this Mac (the prebuilt binary is the fallback)
if xcrun --find swiftc >/dev/null 2>&1 && xcrun swiftc -O "$DIR/orion_status.swift" -o "$DIR/orion-status.new" 2>/dev/null; then
  codesign -s - --force "$DIR/orion-status.new" 2>/dev/null
  rm -f "$DIR/orion-status" && mv "$DIR/orion-status.new" "$DIR/orion-status" && ok "menu-bar app built for this Mac"
fi
if xcrun --find swiftc >/dev/null 2>&1 && xcrun swiftc -O "$DIR/orion_popup_watch.swift" -o "$DIR/orion_popup_watch.new" 2>/dev/null; then
  codesign -s - --force "$DIR/orion_popup_watch.new" 2>/dev/null
  rm -f "$DIR/orion_popup_watch" && mv "$DIR/orion_popup_watch.new" "$DIR/orion_popup_watch" && ok "permission-popup helper built"
fi
rm -f "$HOME/Library/Application Support/orion/orion-status"   # replace it, never overwrite in place
info "Beast mode switches off ORION's yes/no questions until you turn it off again."
info "It is unlocked with a code that you choose (it is stored only as a salted hash)."
if ask "Choose your beast mode code now? (or later: python3 ~/Desktop/orion/set_beast_code.py)"; then
  /usr/bin/python3 "$DIR/set_beast_code.py"
fi
bash "$DIR/setup.sh"   # keys check, login item, watchdog, menu bar, HUD window, permission guide

echo ""
if [ ! -x "$HOME/.orion_voice/venv/bin/python" ]; then
  if ask "Install the voice engine now? Recommended: ORION hears you and talks with it (about 3 GB download)"; then
    bash "$DIR/setup_voice.sh" || warn "voice setup failed; run it again later:  bash ~/Desktop/orion/setup_voice.sh"
  else
    info "later:  bash ~/Desktop/orion/setup_voice.sh  (until then you can type to ORION)"
  fi
fi
info "starting ORION (a fresh start, so the permissions you just granted apply)…"
bash "$DIR/restart.sh" >/dev/null 2>&1
for i in $(seq 1 25); do
  curl -s -m 2 -X POST http://127.0.0.1:8765/ping | grep -q true && break
  sleep 1
done
if curl -s -m 2 -X POST http://127.0.0.1:8765/ping | grep -q true; then
  ok "ORION bridge is running. Self test:"
  curl -s -m 30 -X POST http://127.0.0.1:8765/selftest | /usr/bin/python3 -m json.tool
else
  warn "the bridge has not answered yet; open orion.app in ~/Desktop/orion, then check ~/.orion_bridge.log"
fi
echo ""
echo "=============================================="
echo " DONE. Notes for this Mac:"
echo "  · if you change a permission for orion.app later:  bash ~/Desktop/orion/restart.sh"
echo "  · a Mac mini has no built-in microphone: plug in a mic or headset for voice"
echo "  · Telegram (optional): Settings in the ORION window > Telegram"
echo "  · health check any time: curl -s -X POST http://127.0.0.1:8765/selftest"
echo "=============================================="
bye 0
