# ORION v4 architecture

## Processes

| Process | Started by | Port | Role |
|---|---|---|---|
| `orionbridge.py` (system Python 3.9, stdlib only) | `orion.app` | 8765 | HTTP API, Mac control (mouse, keyboard, AX, screenshots, AppleScript, shell), memory, Telegram, routines. Hosts the agent |
| `orion_agent.py` (module inside the bridge) | bridge | n/a | Jobs, routing, Claude lanes, tools, permission gate, events for the HUD |
| `claude -p` lanes: fast, deep (max on demand) | agent | n/a | Long-lived Claude Code processes in stream-json mode |
| `orion_mcp.py` (one per lane) | each lane | stdio | Offers ORION's tools to Claude; every call goes back to `/agent_mcp` |
| Playwright MCP | agent | 8931 | ORION's own Chromium (profile `~/.orion_browser`) |
| `orion_voice.py` (Python 3.12, `~/.orion_voice/venv`) | agent, kept alive | 8766 | Speech in and out for the HUD over a WebSocket |
| HUD (`orion.html` in a Brave or Chrome app window, profile `~/.orion_hud_profile`) | `orion_hud.sh` | n/a | Microphone, speakers, captions, orb, yes/no, settings |
| `orion-status` | LaunchAgent | n/a | Menu bar item |
| `watchdog.sh` | LaunchAgent, every 60 s | n/a | Reopens `orion.app` if `/ping` fails |

## One spoken turn

```
mic (HUD, echo-cancelled, 16 kHz, 32 ms frames)
  -> WebSocket -> orion_voice.py
       Silero VAD: speech starts -> "speech_start"
       Parakeet every 0.45 s -> "partial" (live caption)
       pause of 260 ms -> Smart Turn: finished?  sure: now.  maybe: at 520 ms.  no: up to 2 s
       Parakeet on the whole utterance -> "final" text        (about 0.38 s after you stop)
  -> HUD -> POST /agent {text, voice:true}
       agent.quick(): stop words, mode switches, instant commands (orion_fast)  -> reply in ms
       else submit(): route() picks a lane, the job goes to that lane's worker
            lane sends one user message to its warm Claude process
            text deltas -> events "delta" -> HUD
  -> HUD forwards deltas to orion_voice.py ("tts")
       sentence splitter -> Phonon -> PCM chunk -> HUD -> speakers  (first word about 0.7 s after "final")
```

## Lanes (orion_agent.py)

- `Proc`: one `claude -p --input-format stream-json --output-format stream-json` process with `--tools ""`, ORION's MCP server, the browser MCP and a system prompt (role, memory, recent conversation). Spawned once, then fed one message per turn.
- `Lane`: fast (sonnet, low), deep (opus, high), max (fable, high). A lane swaps in a fresh warm process when its context passes a limit (`ctx`, `turns` in `LANE_SPECS`).
- Two workers: `fast` and `deep`. A deep job is a background job: the fast lane keeps answering.
- Shared conversation: every exchange gets a sequence number and the lane that handled it (`STATE["history"]`). Before each turn a process is told what it missed (`build_content`). That is how the fast brain knows what the deep brain or an instant command did.
- Stop: an `interrupt` control request ends the turn in about 0.06 s and keeps the session.
- A tool call finds its job through the process id the MCP proxy carries (`ORION_LANE` -> `PROCS`). Developer mode still uses a one-shot `claude -p` with `ORION_JOB`.

## Events the HUD receives (`/agent_events`, long poll)

`job`, `tool`, `delta` (reply text as it is written), `round` (a tool call starts; text so far was a lead-in), `reply` (`streamed`, `speak`, `cancelled`, `silent`, `bg`), `say`, `confirm`, `confirm_done`, `reminder`, `beast`, `watch`, `dev`, `mini`, `brain`, `reload_hud`.

## Voice protocol (HUD <-> orion_voice.py)

HUD sends: `hello {nonce}` and `auth {proof}` (the greeting, below), binary PCM16 frames, `tts {id, text}`, `tts_break`, `tts_end`, `tts_cancel`, `playing {on}`, `mute {on}`, `config {voice | stt}`.
Engine sends: `proof {proof, challenge}`, `ready`, `speech_start {playing}`, `partial`, `barge_in`, `noise {why, resume}`, `final {text, barge, ms}`, `tts_done`, and binary audio: 4-byte header length, JSON header (`id, seq, sr, text, samples`), PCM16.

Greeting: the window and the engine share `voice_key` (in `~/.orion_keys.json`; the bridge puts it in the page's boot data and gives it to the engine as `ORION_VOICE_KEY`). Neither side sends it. The window sends `hello {nonce}`; the engine answers `proof {proof, challenge}`, where proof is HMAC-SHA256 of the nonce under the key; the window checks that and answers `auth {proof}` for the engine's challenge. Until both checks pass, neither side accepts anything else. The bridge token never travels on this socket. A window that was opened before the key existed still sends `hello {token}`: the engine accepts it by comparing the token's SHA-256 with `ORION_TOKEN_SHA` (the public app has this old greeting switched off).

Barge-in while ORION talks: 130 ms of speech -> `speech_start {playing:true}` (HUD lowers the voice) -> at 450 ms the audio so far is transcribed; if it matches what ORION is saying it is its own echo and is dropped, otherwise `barge_in` (HUD suspends the output context) -> `final {barge:true}` (HUD drops the rest, cancels the job, sends the new request with `heard` = what was actually played) or `noise {resume:true}` (HUD resumes at the same sample).

## Mac mini (orion_remote.py)

SSH with a dedicated key and a shared control connection. `RemoteAPI` has the same `route_*` methods as the bridge handler: with a bridge running on the mini the call is posted to its `127.0.0.1:8765` through SSH; otherwise a plain-SSH version handles `run`, `open`, `sysinfo`, `files`, `volume`, `applescript`. The `mac_mini` tool swaps the per-thread API (`ApiSwitch`, `on_remote`) so any listed Mac tool runs there, permission gate included.

## Telegram

One bot, one chat. The token and the chat are in `~/.orion_telegram.json` (owner-only). A new bot belongs to nobody: `/telegram_status` shows a 6-digit code, and only the chat that sends it becomes the owner (15 minutes, five tries, then a new code). Other chats are ignored. `/telegram_clear` disconnects. The polling loop re-reads the settings after every request, so a disconnect cannot be undone by an answer that was still on its way.

## The Mac's permission popups

`orion_popup_watch` (a small Swift helper started by the bridge) reports when a system permission popup appears. If ORION is in the middle of a request it says "press Allow in the popup" (`perm_popup` in `orion_agent.py`), AppleScript calls get up to 90 seconds instead of 20 while the popup is open, and the errors a refusal produces come back in plain words (`perm_note` in `orionbridge.py`).

## Who may call the bridge

The bridge listens on 127.0.0.1 only. Since 2026-11-26 it also refuses (403) any request whose `Host` is not 127.0.0.1 or localhost, or whose `Origin` is not its own page: that shuts out other websites open in a browser and look-alike host names pointed at this Mac. Requests without an `Origin` (the tools, the menu bar app, curl) pass. Cross-origin headers name only the bridge's own page. `/ping`, `/selftest` and the page itself need no token; everything else needs `x-orion-token` (the public app also requires it for `/selftest`).

## State and logs

`~/.orion_agent.json` (history, brain choice), `~/.orion_memory.json`, `~/.orion_episodes.jsonl`, `~/.orion_keys.json` (bridge token, voice key, beast hash), `~/.orion_remote.json`, `~/.orion_voice/config.json` (voice, hearing model), `~/.orion_apps.json`.
Logs: `~/.orion_bridge.log`, `~/.orion_voice.log`, `~/.orion_browser.log`, `~/.orion_latency.jsonl` (one line per request with lane and timings).
`~/.orion_quiet` (if it exists): no Telegram messages, no banners, no `say`. Used for testing.

## Testing without touching the live system

`ORION_STATE_DIR=<dir> ORION_PORT=8799 ORION_VOICE_PORT=8798 ORION_NO_OPEN=1 ORION_NO_TELEGRAM=1 /usr/bin/python3 orionbridge.py` starts a second, isolated bridge. Tools that need Accessibility or Screen Recording only work in the real one (started by `orion.app`).
