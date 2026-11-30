#!/bin/bash
# ORION: pair this Mac with the Mac mini (one time).
# Run it in Terminal:   bash ~/Desktop/orion/pair_mac_mini.sh
# It creates a key just for ORION, puts its public half on the Mac mini (this is the one moment
# the Mac mini's password is needed), checks the connection and tells the running ORION about it.
# After this, say: "on the Mac mini, open Safari" or "what's running on the Mac mini?"
set -e
CONF="$HOME/.orion_remote.json"
KEY="$HOME/.ssh/orion_ed25519"

echo "ORION: pairing with the Mac mini"
echo "The Mac mini must be on, and Remote Login must be enabled on it"
echo "(System Settings > General > Sharing > Remote Login)."
echo
read -r -p "Mac mini address (its Tailscale name or IP address): " HOST
[ -n "$HOST" ] || { echo "An address is needed. On the Mac mini: System Settings > General > Sharing shows it."; exit 1; }
read -r -p "Your user name ON the Mac mini [$USER]: " RUSER;  RUSER="${RUSER:-$USER}"

mkdir -p "$HOME/.ssh" && chmod 700 "$HOME/.ssh"
if [ ! -f "$KEY" ]; then
  ssh-keygen -q -t ed25519 -N "" -C "orion@$(scutil --get LocalHostName 2>/dev/null || hostname)" -f "$KEY"
  echo "Created a key for ORION: $KEY"
fi

echo
echo "Next you are asked for the Mac mini's password for $RUSER. It is used once and not stored."
ssh-copy-id -i "$KEY.pub" -o StrictHostKeyChecking=accept-new "$RUSER@$HOST"

echo
echo "Checking the connection without a password..."
if ! OUT=$(ssh -i "$KEY" -o BatchMode=yes -o ConnectTimeout=8 "$RUSER@$HOST" 'hostname; sw_vers -productVersion; curl -s -m 3 http://127.0.0.1:8765/ping || true'); then
  echo "That did not work. Check the user name, and that Remote Login allows this user."; exit 1
fi
echo "$OUT" | head -2 | sed 's/^/  /'
if echo "$OUT" | grep -q '"ok": true'; then
  echo "  ORION is running on the Mac mini: full control (apps, typing, clicking, screenshots)."
else
  echo "  ORION is not running on the Mac mini: commands, apps, files and volume will work."
  echo "  For screen and keyboard control there too, open orion.app on the Mac mini."
fi

/usr/bin/python3 - "$CONF" "$HOST" "$RUSER" "$KEY" <<'EOF'
import json, os, sys
conf, host, user, key = sys.argv[1:5]
try:
    d = json.load(open(conf))
except Exception:
    d = {}
d.setdefault("nodes", {})["mini"] = {"name": "Mac mini", "host": host, "user": user, "key": key, "port": 22, "bridge_port": 8765}
tmp = conf + ".tmp"
json.dump(d, open(tmp, "w"), indent=1)
os.chmod(tmp, 0o600)
os.replace(tmp, conf)
EOF

TOK=$(/usr/bin/python3 -c "import json,os;print(json.load(open(os.path.expanduser('~/.orion_keys.json')))['bridge_token'])" 2>/dev/null)
curl -s -m 20 -X POST http://127.0.0.1:8765/agent_remote -H "content-type: application/json" -H "x-orion-token: $TOK" \
  -d '{"action":"reload"}' >/dev/null 2>&1 && echo "ORION on this Mac now knows the Mac mini." || echo "Restart ORION (quit and open orion.app) to pick this up."
echo
echo "Done. Try: \"on the Mac mini, open Safari\"."
