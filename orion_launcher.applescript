-- ORION launcher: starts the bridge (or just opens the HUD if it is already running)
-- setup.sh compiles this into orion.app; macOS permissions (Accessibility, Screen Recording) are granted to that app.
do shell script "umask 077; cd \"$HOME/Desktop/orion\" && nohup /usr/bin/python3 orionbridge.py >> \"$HOME/.orion_bridge.log\" 2>&1 &"
