#!/bin/bash
# Restart ORION. Use it after you change a permission for orion.app (macOS applies Screen Recording only to a program
# started after the change) or whenever ORION seems stuck.  bash ~/Desktop/orion/restart.sh
PORT="${ORION_PORT:-8765}"
OLD=$(lsof -ti tcp:"$PORT" -sTCP:LISTEN 2>/dev/null)
if [ -n "$OLD" ]; then
  kill $OLD 2>/dev/null
  for i in $(seq 1 20); do
    lsof -ti tcp:"$PORT" -sTCP:LISTEN >/dev/null 2>&1 || break
    sleep 0.5
  done
fi
/usr/bin/open -a "$HOME/Desktop/orion/orion.app"
for i in $(seq 1 30); do
  if curl -s -m 2 -X POST "http://127.0.0.1:$PORT/ping" | grep -q true; then
    echo "ORION is running."
    exit 0
  fi
  sleep 1
done
echo "ORION has not answered yet. Look at ~/.orion_bridge.log"
exit 1
