# Changelog

## 4.0.1 (2026-11-30): safety and reliability fixes before the public release

- The yes/no gate catches more: a second command after `&`, redirects such as `2>file`, combined flags (`curl -sLo`, `sed -Ei`), downloads with curl, commands touching ORION's keys, AppleScript that runs code, routines with commands. Only a plain yes approves, and the question shows exactly what will happen.
- ORION's memory, conversations and logs are readable by your account only, and the access token is no longer written to the log.
- Fixed: nightly learning stopping after a few weeks, Telegram pairing from group chats, two screenshots at once, a contact matched by part of a name, "close Chrome" quitting ORION's own window, "type ..." typing whole requests, a second window from the menu bar, a stopped reply still being spoken, a microphone opened twice, a window stuck on "Thinking", a voice engine that waited instead of downloading.
- Installer: restarts ORION at the end so new permissions apply, opens itself in Terminal when started without a keyboard, checks for Apple Silicon before the voice download. New `restart.sh`.

## 4.0: first public release (2026-11-30)

- Voice conversation with Claude: a fast brain that answers at once and a deep brain that works in the background.
- Hearing and speaking run locally (Parakeet, Gradium Phonon, Silero VAD, Smart Turn); barge-in while ORION talks.
- Mac control: apps, websites, typing, clicking, screenshots, AppleScript, shell commands, Mail, Messages, FaceTime, Notes, music, reminders and routines.
- Instant commands that need no AI call (apps, volume, media, time, timers).
- Yes/no gate before risky actions; beast mode with a code each owner chooses (`set_beast_code.py`).
- Optional: Telegram, a second Mac over SSH, watch my screen, developer mode with automatic rollback.
- The installer builds the launcher, the menu bar app and the permission-popup helper on your Mac; no prebuilt binaries are shipped.
