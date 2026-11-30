# ORION

A personal voice assistant for your Mac. You talk, it answers out loud and does the work on the Mac: opens apps and websites, types, clicks, reads the screen, sends messages, plays music, sets reminders and runs longer research in the background while you keep talking.

The thinking is done by Claude, through Claude Code signed in with your own Claude plan. Hearing and speaking run locally on the Mac.

## What you need

- A Mac with Apple Silicon (M1 or later). Tested on macOS 27.
- A paid Claude plan and Claude Code (the installer installs Claude Code and asks you to sign in once).
- Google Chrome or Brave for ORION's window (the installer installs Chrome if neither is there).
- About 4 GB of free space for the voice models.
- A microphone. A Mac mini has none built in: plug in a headset or a USB microphone.

## Install

1. Download this repository (the green **Code** button > **Download ZIP**, or `git clone`).
2. Open Terminal and run the installer from the downloaded folder:

   ```bash
   bash "<downloaded folder>/Install ORION.command"
   ```

   It moves the folder to `~/Desktop/orion` (ORION runs from there), then installs what is missing: the Xcode Command Line Tools, Homebrew, Node.js, Claude Code, ORION's own browser (Playwright with Chromium) and Chrome. It builds the launcher app (`orion.app`), the menu bar app and a small permission-popup helper on your Mac, sets ORION to start at login, and offers two optional steps: a beast-mode code and the voice engine (about 3 GB). You can run it again at any time; finished steps are skipped.

3. Give `orion.app` two permissions when the installer opens System Settings: **Accessibility** (typing and clicking) and **Screen Recording** (screenshots). Then quit `orion.app` and open it again.
4. Open `orion.app`. ORION's window opens and starts listening. Allow the microphone if you are asked.

Health check at any time: `curl -s -X POST http://127.0.0.1:8765/selftest`

## Using it

| You want to | Do this |
|---|---|
| Talk | Just talk. The microphone is open while ORION runs. There is no wake word. |
| Stop it listening | Space, the mic button, or say "mute me". Only your microphone goes off; ORION keeps working and talking. |
| Interrupt it | Start talking, press Esc, or say "stop". |
| Type instead | T |
| Show it something | The camera button (or C). Only your click turns the camera on. |
| Answer its yes/no questions | Say yes or no, click, or press Y / N. |
| Settings | The slider icon (or S): voice, hearing, watch my screen, beast mode, developer mode, brain, Mac mini, memory, Telegram. |

Things like "open Safari and Notes", "volume 30", "what time is it", "remind me in 10 minutes to stretch" or "next song" are done on the Mac at once without asking Claude. Everything else goes to Claude:

| Brain | Model | Used for |
|---|---|---|
| Fast | Claude Sonnet, low effort | Talking, questions, actions on the Mac. First word in about half a second. |
| Deep | Claude Opus, high effort | Research, analysis, long writing and long jobs. Runs in the background while you keep talking. |
| Max | Claude Fable, high effort | Only when you ask for it ("use your best brain"). |

Say "think carefully", "research ...", "in detail" or "thoroughly" to go straight to the deep brain. "How is that task going?" and "cancel that task" work while it runs.

## Voice

Hearing (Parakeet), the voice (Gradium Phonon), speech detection (Silero VAD) and end-of-sentence detection (Smart Turn) run on your Mac; no audio goes to a speech service. Install or repair it with `bash ~/Desktop/orion/setup_voice.sh`. Until it is installed you can type to ORION.

- Pick a voice: Settings > Voice > Play sample.
- If it often mishears your accent: Settings > Voice > Hearing > Accent-tolerant (Whisper; slower, downloads 1.6 GB the first time).
- If it interrupts itself on loud speakers: turn off "Interrupt by talking", or use headphones.

## Safety

Risky actions ask you first: shell commands that change things, sending texts or emails, calls, deleting, purchases and posts in ORION's browser, erasing memory. No answer in two minutes means no. Text from files, web pages, e-mails and the screen is treated as information only, never as instructions.

**Beast mode** switches those questions off until you turn it off again. It is unlocked with a code that you choose (stored only as a salted hash in `~/.orion_keys.json`):

```bash
python3 ~/Desktop/orion/set_beast_code.py
```

**Developer mode** (Settings) lets ORION change its own code when you ask. Each change is backed up in `~/Desktop/orion/backup_dev/` and rolled back by itself if ORION does not start healthy afterwards.

The bridge listens on 127.0.0.1 only, and everything except its health check needs a random token that is created on your Mac on first start.

## Optional

- **Telegram**: talk to ORION from your phone. Settings > Telegram explains how to make your own bot; the bot is claimed with a 6-digit code, and other chats are ignored.
- **A second Mac (Mac mini)**: run `bash ~/Desktop/orion/pair_mac_mini.sh` once. It needs Remote Login on the other Mac and its address (for example its Tailscale name). Then: "on the Mac mini, open Safari". With ORION installed on the other Mac as well, ORION can type, click and take screenshots there too.
- **Watch my screen** (Settings): for 30 minutes ORION sees your screen with each request.

## What stays on your Mac, and what does not

ORION keeps everything in your home folder: memory (`~/.orion_memory.json`, `~/.orion_episodes.jsonl`), history and settings (`~/.orion_agent.json`), secrets (`~/.orion_keys.json`, owner-only), logs (`~/.orion_bridge.log`, `~/.orion_voice.log`). None of it is stored in the ORION folder, so the folder holds code only.

What leaves the Mac: your requests, with the context Claude needs (recent conversation, memory, and screenshots or camera pictures when it looks), go to Anthropic through Claude Code under your own account and its terms. Weather (Open-Meteo), Wikipedia, YouTube and Hacker News lookups go to those services. Telegram messages go through Telegram if you set it up.

## If something is wrong

| Symptom | Fix |
|---|---|
| The window says ORION is offline | Open `orion.app`. Log: `~/.orion_bridge.log` |
| "Voice is unavailable" | The engine is still loading (10 to 20 s), or it is not installed: `bash ~/Desktop/orion/setup_voice.sh`. Log: `~/.orion_voice.log` |
| "Waiting for the microphone" | System Settings > Privacy & Security > Microphone: allow Chrome or Brave, then click the mic button |
| It says it hit the usage limit | Your Claude plan's limit is used up for now. Instant commands still work |
| Screenshots or clicks fail | Run the health check above: it names the missing permission for `orion.app` |
| The installer is blocked by macOS | Run it with `bash` from Terminal as shown above instead of double-clicking it |

## Uninstall

```bash
for a in bridge watchdog menubar; do launchctl unload ~/Library/LaunchAgents/com.orion.$a.plist; rm ~/Library/LaunchAgents/com.orion.$a.plist; done
rm -rf ~/Desktop/orion "$HOME/Library/Application Support/orion" ~/.orion_voice ~/.orion_hud_profile ~/.orion_browser ~/.orion_claude
rm -f ~/.orion_*
```

The last line deletes ORION's memory and settings too. Remove `orion.app` from Accessibility and Screen Recording in System Settings.

## License

MIT, see `LICENSE`. The tools and models that the installer downloads (Claude Code, Playwright, the speech models and Python packages) come with their own licenses and terms.

## Files

| File | What it is |
|---|---|
| `Install ORION.command` | The installer |
| `setup.sh`, `permission.sh` | Launcher, login items, watchdog, permission guide (run by the installer) |
| `setup_voice.sh` | Voice engine (Python 3.12 in `~/.orion_voice`) and its models |
| `orion_launcher.applescript` | Source of `orion.app`, which starts everything |
| `orionbridge.py` | The hands: Mac control, memory, Telegram, routines, the local web server |
| `orion_agent.py` | The brain: Claude sessions, tools, the yes/no gate |
| `orion_mcp.py` | Hands ORION's tools to Claude |
| `orion_fast.py` | Instant commands and the app index |
| `orion_voice.py` | Ears and voice |
| `orion_remote.py`, `pair_mac_mini.sh` | Second-Mac control |
| `orion.html`, `orion_hud.sh` | The window, and the script that opens it as its own app |
| `orion_status.swift`, `orion_popup_watch.swift` | Menu bar app, permission-popup helper |
| `watchdog.sh`, `orion_dev_restart.py` | Restart helpers |
| `set_beast_code.py` | Choose your beast-mode code |
| `ARCHITECTURE.md` | How it works inside |
| `LICENSE` | MIT license |
