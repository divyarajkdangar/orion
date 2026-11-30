#!/usr/bin/env python3
# ============================================================
#  ORION BRIDGE v4.0 - the hands: full Mac control
#  + Hosts the agent brain (orion_agent.py): HUD, Telegram and
#      routines share one agent; risky actions ask YES/NO
#  + Starts and supervises the voice engine (orion_voice.py)
#      and opens the HUD in its own app window
#  + Real mouse engine (CGEvent via ctypes, zero deps):
#      move / left / right / double click / drag / scroll
#  + Real keyboard engine: keystroke typing (clipboard-safe)
#      with clipboard-paste fallback + clipboard save/restore
#  + Accessibility engine (JXA): click elements BY NAME,
#      dump the UI tree of any app
#  + Exact screen geometry (CGDisplayBounds) for vision clicks
#  + Media: Music.app search & play, Spotify search open
#  + Learning brain: episode log + nightly reflection (Claude)
#      -> facts + insights
#  + Security: the bridge token lives in ~/.orion_keys.json
#      (chmod 600); the page receives it only on tokenized URLs
#  + /selftest tells you exactly which permission is missing
#  v4.0: no free cloud APIs and no local Ollama models any more.
#  Zero dependencies. Python 3 stdlib + system frameworks.
# ============================================================
import json, os, re, sys, time, subprocess, base64, tempfile, threading, webbrowser
import urllib.request, urllib.error, urllib.parse
import ctypes, secrets as _secrets
os.umask(0o077)      # every file ORION writes (memory, conversations, logs) is readable by this account only
import orion_agent   # the brain (agent loop, tools, permission gate)
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# ---------------- CONFIG ----------------
PORT        = int(os.environ.get("ORION_PORT", "8765"))
FULL_ACCESS = True
STATE_DIR   = os.environ.get("ORION_STATE_DIR") or os.path.expanduser("~")   # a test instance keeps its own state
MEM_FILE    = os.path.join(STATE_DIR, ".orion_memory.json")
EP_FILE     = os.path.join(STATE_DIR, ".orion_episodes.jsonl")
TG_FILE     = os.path.join(STATE_DIR, ".orion_telegram.json")
KEYS_FILE   = os.path.expanduser("~/.orion_keys.json")
QUIET_FILE  = os.path.join(STATE_DIR, ".orion_quiet")     # while it exists: no banners, no `say`, no Telegram
NO_TELEGRAM = os.environ.get("ORION_NO_TELEGRAM", "") != ""
AUTO_OPEN   = os.environ.get("ORION_NO_OPEN", "") == ""
ROOT        = os.path.dirname(os.path.abspath(__file__))
REFLECT_MIN_EPISODES = 5      # new episodes before a reflection is worth it
# -----------------------------------------

ALLOW_PREFIXES = ("open ", "say ", "ls", "cat ", "head ", "pwd", "df", "uptime",
                  "pmset", "top -l", "sysctl", "mdfind", "whoami", "date", "echo ",
                  "osascript -e set volume", "sw_vers", "system_profiler")
DENY_PATTERNS = [r"rm\s+-rf\s+/(?:\s|$)", r"mkfs", r"diskutil\s+erase", r":\(\)\{.*\};\:"]

KEYCODES = {"return": 36, "enter": 36, "tab": 48, "escape": 53, "esc": 53, "space": 49,
            "delete": 51, "backspace": 51, "forwarddelete": 117, "up": 126, "down": 125,
            "left": 123, "right": 124, "home": 115, "end": 119, "pageup": 116, "pagedown": 121}
MODMAP = {"cmd": "command down", "command": "command down", "ctrl": "control down",
          "control": "control down", "alt": "option down", "option": "option down",
          "shift": "shift down", "fn": "function down"}

_mem_lock = threading.RLock()
_tg_lock = threading.Lock()
_pulse_lock = threading.Lock()
pulse_q = []
pulse_acked = {}

# ============================================================
#  SECRETS — read from ~/.orion_keys.json (never in this file)
# ============================================================
def load_keys():
    """Load bridge auth value + cloud keys from ~/.orion_keys.json.
    Missing/empty auth value -> generate one (existing keys are preserved).
    Missing file -> create it with a freshly generated random value."""
    d = {}
    try:
        with open(KEYS_FILE) as f:
            d = json.load(f)
        if not isinstance(d, dict):
            d = {}
    except Exception:
        d = {}
    if not isinstance(d.get("keys"), dict):
        d["keys"] = {}
    fresh = False
    if not d.get("voice_key"):
        d["voice_key"] = _secrets.token_hex(24)      # shared only with the voice engine and the window
        fresh = True
    if not d.get("bridge_token"):
        # generated at runtime with the stdlib CSPRNG, never a literal
        d["bridge_token"] = "orion-" + _secrets.token_hex(12)
        fresh = True
    if fresh:
        try:
            with open(KEYS_FILE, "w") as f:
                json.dump(d, f, indent=2)
            os.chmod(KEYS_FILE, 0o600)
        except Exception:
            pass
    return d

KEYS = load_keys()


def bridge_token():
    """The bridge auth value, sourced from ~/.orion_keys.json at startup."""
    return KEYS["bridge_token"]


def voice_key():
    return KEYS["voice_key"]


def quiet():
    return os.path.exists(QUIET_FILE)


def req_log(line):
    try:
        with open("/tmp/orion_requests.log", "a") as lg:
            lg.write(line + "\n")
    except Exception:
        pass


# ============================================================
#  CG ENGINE — real mouse events + display geometry (ctypes)
# ============================================================
class CGPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

class CGSize(ctypes.Structure):
    _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]

class CGRect(ctypes.Structure):
    _fields_ = [("origin", CGPoint), ("size", CGSize)]

CG = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
CG.CGEventCreateMouseEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint32, CGPoint, ctypes.c_uint32]
CG.CGEventCreateMouseEvent.restype = ctypes.c_void_p
CG.CGEventPost.argtypes = [ctypes.c_int, ctypes.c_void_p]
CG.CGEventPost.restype = None
CG.CGEventSetIntegerValueField.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int64]
CG.CGEventSetIntegerValueField.restype = None
CG.CGEventCreateScrollWheelEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
                                             ctypes.c_int32, ctypes.c_int32]
CG.CGEventCreateScrollWheelEvent.restype = ctypes.c_void_p
CG.CGMainDisplayID.restype = ctypes.c_uint32
CG.CGDisplayBounds.argtypes = [ctypes.c_uint32]
CG.CGDisplayBounds.restype = CGRect
CG.CGWindowListCreateImage.argtypes = [CGRect, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32]
CG.CGWindowListCreateImage.restype = ctypes.c_void_p
CG.CGEventCreate.argtypes = [ctypes.c_void_p]
CG.CGEventCreate.restype = ctypes.c_void_p
CG.CGEventGetLocation.argtypes = [ctypes.c_void_p]
CG.CGEventGetLocation.restype = CGPoint

kCGEventMouseMoved = 5
kCGEventLeftDown, kCGEventLeftUp = 1, 2
kCGEventRightDown, kCGEventRightUp = 3, 4
kCGHIDEventTap = 0
kCGMouseEventClickState = 1
SCREEN_W, SCREEN_H = 1440, 900
try:
    _b = CG.CGDisplayBounds(CG.CGMainDisplayID())
    SCREEN_W, SCREEN_H = int(_b.size.width), int(_b.size.height)
except Exception:
    pass


def screen_size():
    return SCREEN_W, SCREEN_H


def _post(ev):
    if ev:
        CG.CGEventPost(kCGHIDEventTap, ev)


def mouse_pos():
    try:
        ev = CG.CGEventCreate(None)
        p = CG.CGEventGetLocation(ev)
        return int(p.x), int(p.y)
    except Exception:
        return None, None


def cg_move(x, y):
    _post(CG.CGEventCreateMouseEvent(None, kCGEventMouseMoved, CGPoint(float(x), float(y)), 0))


def cg_click(x, y, button="left", clicks=1):
    x, y = float(x), float(y)
    btn = 1 if button == "right" else 0
    down, up = (kCGEventRightDown, kCGEventRightUp) if button == "right" else (kCGEventLeftDown, kCGEventLeftUp)
    cg_move(x, y)
    time.sleep(0.02)
    for i in range(max(1, min(3, int(clicks)))):
        d = CG.CGEventCreateMouseEvent(None, down, CGPoint(x, y), btn)
        if clicks > 1:
            CG.CGEventSetIntegerValueField(d, kCGMouseEventClickState, i + 1)
        _post(d)
        time.sleep(0.03)
        u = CG.CGEventCreateMouseEvent(None, up, CGPoint(x, y), btn)
        if clicks > 1:
            CG.CGEventSetIntegerValueField(u, kCGMouseEventClickState, i + 1)
        _post(u)
        time.sleep(0.06)
    return True


def cg_drag(x1, y1, x2, y2, steps=24):
    x1, y1, x2, y2 = float(x1), float(y1), float(x2), float(y2)
    cg_move(x1, y1)
    time.sleep(0.08)
    d = CG.CGEventCreateMouseEvent(None, kCGEventLeftDown, CGPoint(x1, y1), 0)
    _post(d)
    time.sleep(0.1)
    for i in range(1, steps + 1):
        t = i / float(steps)
        cg_move(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t)
        time.sleep(0.012)
    u = CG.CGEventCreateMouseEvent(None, kCGEventLeftUp, CGPoint(x2, y2), 0)
    _post(u)
    return True


def cg_scroll(dy, dx=0):
    dy = max(-3000, min(3000, int(dy)))
    dx = max(-3000, min(3000, int(dx)))
    ev = CG.CGEventCreateScrollWheelEvent(None, 0, 2, dy, dx)
    if not ev:
        return False
    _post(ev)
    return True


def has_screen_recording():
    """True if this process may capture screen content (CGWindowListCreateImage test)."""
    try:
        nullrect = CGRect(CGPoint(float("inf"), float("inf")), CGSize(0, 0))
        img = CG.CGWindowListCreateImage(nullrect, 1, 0, 0)  # OnScreenOnly, all windows
        return bool(img)
    except Exception:
        return False

# ============================================================
#  SHELL / APPLESCRIPT / JXA HELPERS
# ============================================================
def run(cmd, timeout=60):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                           timeout=timeout, cwd=os.path.expanduser("~"))
        return r.stdout, r.stderr, r.returncode
    except subprocess.TimeoutExpired:
        return "", "command timed out", 124
    except Exception as e:
        return "", str(e), 1


# The behaviours first written for the downloadable app: spoken "press Allow" when the Mac shows a permission popup,
# longer patience while such a popup is open, one answer for things said while busy, the Mac's Contacts as a second
# place to look people up, and the camera. False switches all of them off.
EXTRAS = True
# The app shell watches for the Mac's own permission popups and reports them here (orion_agent.perm_popup).
PERM = {"on": False, "since": 0.0, "last_hint": 0.0, "apps": [], "apps_ts": 0.0}


def script_apps(lines):
    """The apps an AppleScript talks to, for example ["Messages"]."""
    found = []
    for a in re.findall(r'application (?:id )?"([^"]{1,60})"', "\n".join(lines)):
        if a != "System Events" and a not in found:
            found.append(a)
    return found


def perm_note(err, apps=(), asking=False):
    """Plain words for the errors macOS gives when a permission is missing, so ORION can tell the person what to do."""
    e = err or ""
    who = apps[0] if apps else "that app"
    if "-1743" in e or "Not authorized to send Apple events" in e:
        return e + ("\nBLOCKED_BY_MACOS: ORION is not allowed to control %s. The person can allow it in System Settings > "
                    "Privacy & Security > Automation, under ORION. Tell them that in one sentence; nothing was done." % who)
    if "-1719" in e or "-25211" in e or "assistive access" in e:
        return e + ("\nBLOCKED_BY_MACOS: clicking and typing are not allowed. The person can allow it in System Settings > "
                    "Privacy & Security > Accessibility by switching on ORION. Tell them that in one sentence.")
    if asking or "-1712" in e or "timed out" in e.lower():
        return e + ("\nPOSSIBLE_PERMISSION_WAIT: the Mac may be showing a popup that asks whether ORION may use %s, and it was "
                    "not answered in time. Nothing was done. Ask the person to press Allow in that popup, then try again." % who)
    return e


def osa(lines, timeout=20):
    if isinstance(lines, str):
        lines = [lines]
    cmd = ["osascript"]
    for l in lines:
        cmd += ["-e", l]
    if not EXTRAS:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            return r.stdout, r.stderr, r.returncode
        except Exception as e:
            return "", str(e), 1
    # While one of the Mac's permission popups is on screen the script is only waiting for the person, so
    # it gets more time; and the errors a missing permission produces come back explained.
    apps = script_apps(lines)
    PERM["apps"], PERM["apps_ts"] = apps, time.time()
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    except Exception as e:
        return "", str(e), 1
    t0 = time.time()
    while True:
        try:
            out, err = p.communicate(timeout=0.5)
            break
        except subprocess.TimeoutExpired:
            waited = time.time() - t0
            asking = PERM["on"] and time.time() - PERM["since"] < 120
            if waited > (max(timeout, 90) if asking else timeout):
                p.kill()
                try:
                    out, err = p.communicate(timeout=3)
                except Exception:
                    out, err = "", ""
                return out or "", perm_note("timed out after %d seconds" % int(waited), apps, asking), 1
    return out, (perm_note(err, apps) if p.returncode else err), p.returncode


AX_JS = r'''
function run(argv) {
  var appName = argv[0] || '';
  var query = (argv[1] || '').toLowerCase();
  var mode = argv[2] || 'dump';
  var SE = Application('System Events');
  var proc;
  try { proc = SE.processes.byName(appName); proc.name(); }
  catch (e) { return JSON.stringify({ok: false, error: 'process not running: ' + appName}); }
  var out = [], found = [], visited = 0;
  var MAXVISIT = 700, MAXDEPTH = 14;
  function walk(el, depth) {
    if (visited >= MAXVISIT || depth > MAXDEPTH) return;
    visited++;
    var role = '', name = '', val = '', pos = null, sz = null;
    try { role = el.role() || ''; } catch (e) {}
    if (!role) return;
    try { name = el.name() || ''; } catch (e) {}
    try { var v = el.value(); if (typeof v === 'string' || typeof v === 'number') val = String(v); } catch (e) {}
    var desc = '', help = '';
    try { desc = el.description() || ''; } catch (e) {}
    try { help = el.help() || ''; } catch (e) {}
    try { pos = el.position(); } catch (e) {}
    try { sz = el.size(); } catch (e) {}
    if (out.length < 220) {
      out.push(role + ' | ' + String(name).slice(0, 60) +
        (val ? ' = ' + val.slice(0, 40) : '') +
        (pos && pos.length === 2 ? ' | @' + Math.round(pos[0]) + ',' + Math.round(pos[1]) : ''));
    }
    if (query) {
      var hay = (name + ' ' + val + ' ' + desc + ' ' + help).toLowerCase();
      if (hay.indexOf(query) !== -1 && pos && pos.length === 2) {
        found.push({ role: role, name: String(name || desc).slice(0, 80), value: val.slice(0, 60),
                     x: pos[0], y: pos[1], w: (sz && sz.length === 2) ? sz[0] : 0,
                     h: (sz && sz.length === 2) ? sz[1] : 0, depth: depth });
      }
    }
    var kids = [];
    try { kids = el.uiElements(); } catch (e) {}
    for (var i = 0; i < kids.length && visited < MAXVISIT; i++) walk(kids[i], depth + 1);
  }
  var wins = [];
  try { wins = proc.windows(); } catch (e) {}
  for (var i = 0; i < wins.length; i++) walk(wins[i], 0);
  if (mode === 'find') {
    var CLICKABLE = /button|checkbox|radio|menu item|tab|row|cell|link|popup|slider|search|item/i;
    found.sort(function (a, b) {
      var ca = CLICKABLE.test(a.role) ? 0 : 1, cb = CLICKABLE.test(b.role) ? 0 : 1;
      return ca - cb || a.depth - b.depth;
    });
    return JSON.stringify({ ok: true, best: found[0] || null, matches: found.slice(0, 6), visited: visited });
  }
  return JSON.stringify({ ok: true, tree: out, visited: visited });
}
'''
AX_JS_PATH = os.path.join(tempfile.gettempdir(), "orion_ax.js")
try:
    with open(AX_JS_PATH, "w") as f:
        f.write(AX_JS)
except Exception:
    AX_JS_PATH = None


def ax_query(app, query="", mode="dump", timeout=30):
    """Query the Accessibility tree. mode='find' returns best match for query."""
    if not AX_JS_PATH:
        return {"ok": False, "error": "ax engine unavailable"}
    try:
        r = subprocess.run(["osascript", "-l", "JavaScript", AX_JS_PATH,
                            app or "", query or "", mode],
                           capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0:
            return {"ok": False, "error": (r.stderr or "ax query failed").strip()[:300]}
        return json.loads(r.stdout)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "accessibility scan timed out (app too complex) — use vision click"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def wait_frontmost(name, tries=12):
    n = name.lower().replace(".app", "").replace(" ", "")
    for _ in range(tries):
        out, _, _ = osa('tell application "System Events" to get name of first application process whose frontmost is true')
        a = (out or "").strip().lower().replace(".app", "").replace(" ", "")
        if a and (n in a or a in n):
            return True
        time.sleep(0.5)
    return False


def frontmost_app():
    out, _, _ = osa('tell application "System Events" to get name of first application process whose frontmost is true')
    return (out or "").strip()


def notify(title, text):
    if quiet():
        return
    # argv list, not a shell string: an apostrophe in the text used to break the command
    osa('display notification "%s" with title "%s"' % (esc_as(str(text)[:180]), esc_as(str(title)[:60])), 10)


def esc_as(s):
    return str(s).replace("\\", "\\\\").replace('"', '\\"')


# ============================================================
#  KEYBOARD ENGINE — keystroke typing + clipboard fallback
# ============================================================
def clipboard_get():
    try:
        r = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=5)
        return r.stdout if r.returncode == 0 else None
    except Exception:
        return None


def clipboard_set(text):
    try:
        subprocess.run(["pbcopy"], input=text, text=True, timeout=5)
        return True
    except Exception:
        return False


def type_keystrokes(text):
    """Type text via System Events keystroke (does not touch the clipboard)."""
    for i in range(0, len(text), 60):
        chunk = text[i:i + 60]
        esc = chunk.replace("\\", "\\\\").replace('"', '\\"')
        out, err, rc = osa('tell application "System Events" to keystroke "%s"' % esc, 15)
        if rc != 0:
            return False, (err or "").strip()[:300]
        time.sleep(0.02)
    return True, ""


def type_via_paste(text):
    """Paste text via clipboard, restoring the previous text clipboard after."""
    saved = clipboard_get()
    if not clipboard_set(text):
        return False, "clipboard write failed"
    time.sleep(0.05)
    out, err, rc = osa('tell application "System Events" to keystroke "v" using {command down}', 15)
    time.sleep(0.15)
    if saved is not None and saved != text:
        clipboard_set(saved)
    if rc != 0:
        return False, (err or "").strip()[:300] or "paste failed"
    return True, ""


def do_type(text, app=None, paste=None, delay_ms=0):
    """The one true typing entry point."""
    text = str(text)
    if app:
        osa('tell application "%s" to activate' % esc_as(app), 10)
        time.sleep(0.4)
    if delay_ms:
        time.sleep(min(3.0, float(delay_ms) / 1000.0))
    if not text:
        return {"ok": False, "error": "empty text"}
    force_paste = bool(paste) if paste is not None else ("\n" in text or len(text) > 240)
    if force_paste:
        ok, err = type_via_paste(text)
        method = "paste"
    else:
        ok, err = type_keystrokes(text)
        method = "keystroke"
        if not ok:
            ok, err = type_via_paste(text)
            method = "paste-fallback"
    if not ok:
        return {"ok": False, "error": err or "typing failed",
                "hint": "Grant Accessibility to the app running this bridge (see /selftest)"}
    return {"ok": True, "typed": text[:200], "method": method}


# ============================================================
#  MEMORY CORE v3 — facts + insights + digest + episodes
# ============================================================
def mem_load():
    try:
        with open(MEM_FILE) as f:
            m = json.load(f)
    except Exception:
        m = {}
    if "facts" not in m or not isinstance(m.get("facts"), dict):
        m["facts"] = {}
    # migrate old format (digest lived inside facts)
    if "_digest" in m["facts"]:
        m.setdefault("digest", m["facts"].pop("_digest"))
    if "insights" not in m or not isinstance(m.get("insights"), list):
        m["insights"] = []
    if "digest" not in m or not isinstance(m.get("digest"), str):
        m["digest"] = ""
    if "routines" not in m or not isinstance(m.get("routines"), list):
        m["routines"] = []
    return m


def mem_save(m):
    with _mem_lock:
        tmp = MEM_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(m, f, indent=2)
        os.replace(tmp, MEM_FILE)   # atomic: a crash mid-write never corrupts memory


def mem_update(fn):
    """Load -> fn(m) -> save, all under one lock, so concurrent writers
    (HTTP handlers, scheduler, reflection, agent) never lose each other's changes."""
    with _mem_lock:
        m = mem_load()
        r = fn(m)
        mem_save(m)
        return r


def mem_digest(user_text, reply_text):
    line = "[%s] USER: %s | ORION: %s\n" % (
        datetime.now().strftime("%Y-%m-%d %H:%M"), str(user_text)[:180], str(reply_text)[:280])

    def add(m):
        m["digest"] = (m.get("digest", "") + line)[-4000:]
    mem_update(add)


# ---- episodes: raw conversation log the brain learns from ----
def episode_count():
    try:
        with open(EP_FILE) as f:
            return sum(1 for _ in f)
    except Exception:
        return 0


def log_episode(user_text, orion_text):
    try:
        with open(EP_FILE, "a") as f:
            f.write(json.dumps({"ts": datetime.now().isoformat(timespec="minutes"),
                                "user": str(user_text)[:600],
                                "orion": str(orion_text)[:900]}) + "\n")
        if episode_count() > 500:  # keep the file bounded
            with open(EP_FILE) as f:
                lines = f.readlines()
            with open(EP_FILE, "w") as f:
                f.writelines(lines[-400:])
    except Exception:
        pass


def slugify(k):
    return re.sub(r"[^a-z0-9_]+", "_", str(k).strip().lower()).strip("_")[:48]


def run_reflection():
    """The learning brain: extract durable facts + insights from episodes, once a day, with Claude.
    The slow model call happens OUTSIDE the memory lock; results are merged
    into a fresh copy of memory afterwards, so nothing written meanwhile is lost."""
    today = datetime.now().strftime("%Y-%m-%d")
    try:
        with open(EP_FILE) as f:
            lines = f.readlines()
    except Exception:
        lines = []

    def stamp(m):
        m["last_reflection"] = today
        m["episodes_at_reflection"] = len(lines)

    base = mem_load().get("episodes_at_reflection", 0)
    if len(lines) <= base:
        mem_update(stamp)
        return {"ok": True, "learned_facts": 0, "insights": 0, "note": "no new episodes"}
    excerpt = "".join(lines[-160:])[-14000:]
    episodes = []
    for ln in excerpt.splitlines():
        try:
            e = json.loads(ln)
            episodes.append("[%s] USER: %s | ORION: %s" % (e.get("ts", ""), e.get("user", ""), e.get("orion", "")))
        except Exception:
            pass
    if not episodes:
        mem_update(stamp)
        return {"ok": True, "learned_facts": 0, "insights": 0, "note": "no readable episodes"}

    system = ("You extract long-term memory from logs of a user's conversations with their AI "
              "assistant ORION, on the user's own Mac.")
    user = ("CONVERSATION LOG (oldest first):\n" + "\n".join(episodes) +
            "\n\nExtract durable facts and preferences about the user — things still true weeks "
            "later (name, home city, work, people in their life, music tastes, habits, goals, "
            "ongoing projects, how they like ORION to behave). Ignore one-off questions and "
            "anything transient. Reply with ONLY JSON:\n"
            '{"facts": {"snake_case_key": "short value"}, "insights": ["short observation"]}\n'
            "Max 10 facts, max 4 insights. If nothing durable, reply "
            '{"facts": {}, "insights": []}.')
    try:
        res = orion_agent.llm_json(system, user)
    except Exception as e:
        return {"ok": False, "error": "reflection deferred: %s" % str(e)[:120]}     # not stamped: tried again later
    counts = [0, 0]

    def merge(m):
        stamp(m)
        if not isinstance(res, dict):
            return
        for k, v in (res.get("facts") or {}).items():
            key = slugify(k)
            if key and key not in m["facts"] and v and len(str(v)) < 300:
                m["facts"][key] = str(v)
                counts[0] += 1
        seen = set(re.sub(r"\W+", " ", x.lower()).strip() for x in m["insights"])
        for ins in (res.get("insights") or []):
            if isinstance(ins, str) and 10 < len(ins) < 300:
                n = re.sub(r"\W+", " ", ins.lower()).strip()
                if n and n not in seen:
                    m["insights"].append(ins)
                    seen.add(n)
                    counts[1] += 1
        m["insights"] = m["insights"][-30:]
    mem_update(merge)
    if counts[0] or counts[1]:
        notify("ORION Brain", "Learned %d new facts, %d insights while you were away." % (counts[0], counts[1]))
    return {"ok": True, "learned_facts": counts[0], "insights": counts[1], "model": "claude"}


_reflect_lock = threading.Lock()


def maybe_reflect():
    """Called periodically from sched_loop; runs reflection when due."""
    if not _reflect_lock.acquire(blocking=False):
        return  # a reflection is already running
    started = False
    try:
        m = mem_load()
        today = datetime.now().strftime("%Y-%m-%d")
        if m.get("last_reflection") == today:
            return
        total = episode_count()
        base = m.get("episodes_at_reflection", 0)
        if total < base:          # the episodes file was trimmed below the last count: count again from here
            def rebase(mm):
                mm["episodes_at_reflection"] = total
            mem_update(rebase)
            base = total
        if total < base + REFLECT_MIN_EPISODES:
            # first ever sighting -> stamp baseline without learning
            if not m.get("last_reflection"):
                def stamp(mm):
                    mm["last_reflection"] = today
                    mm["episodes_at_reflection"] = total
                mem_update(stamp)
            return
        def job():
            try:
                run_reflection()
            finally:
                _reflect_lock.release()
        threading.Thread(target=job, daemon=True).start()
        started = True
    finally:
        if not started:
            _reflect_lock.release()


# ============================================================
#  TELEGRAM (carried over from v2.3)
# ============================================================
def tg_load():
    try:
        with open(TG_FILE) as f:
            return json.load(f)
    except Exception:
        c = {}
        c["token"] = ""
        c["chat_id"] = ""
        c["offset"] = 0
        return c


def tg_save(c):
    with _tg_lock:   # atomic and owner-only: this file holds the bot token
        tmp = TG_FILE + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(c, f, indent=2)
        os.chmod(tmp, 0o600)
        os.replace(tmp, TG_FILE)


TG_API = (os.environ.get("ORION_TG_API") or "https://api.telegram.org").rstrip("/")     # tests point this at a stand-in
TG_PAIR = {"code": "", "until": 0.0, "wrong": 0}      # the code the owner sends to a new bot to claim it
_tg_told = {}                                          # chat id -> when it was last told the bot is not connected


def tg_pair_code(new=False):
    """A new bot belongs to nobody. Whoever sends it this code, shown only in ORION's window, becomes its owner.
    (Until 2026-11-26 the first chat to write to the bot became the owner, and a bot's name can be found by anyone.)"""
    if new or not TG_PAIR["code"] or time.time() > TG_PAIR["until"] or TG_PAIR["wrong"] >= 5:
        TG_PAIR.update({"code": "%06d" % _secrets.randbelow(1000000), "until": time.time() + 900, "wrong": 0})
    return TG_PAIR["code"]


def tg_api(botkey, method, params=None, timeout=30):
    url = "%s/bot%s/%s" % (TG_API, botkey, method)
    if params:
        data = urllib.parse.urlencode(params).encode()
        req = urllib.request.Request(url, data=data)
    else:
        req = url
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def tg_loop():
    """Telegram is a full remote: messages go straight to the agent (no browser
    needed) and inline YES/NO buttons answer permission requests."""
    while True:
        try:
            c = tg_load()
            if c.get("token"):
                params = {"timeout": 25,
                          "allowed_updates": json.dumps(["message", "edited_message", "callback_query"])}
                if c.get("offset"):
                    params["offset"] = c["offset"]
                data = tg_api(c["token"], "getUpdates", params, timeout=35)
                for u in data.get("result", []):
                    # This request may have waited 25 seconds. If Telegram was disconnected or pointed at another bot
                    # meanwhile, what came back belongs to the old connection: drop it, and never write the old
                    # settings back over the new ones.
                    cur = tg_load()
                    if cur.get("token") != c["token"]:
                        break
                    c = cur
                    c["offset"] = u["update_id"] + 1
                    tg_save(c)
                    if u.get("callback_query"):
                        orion_agent.on_tg_callback(u["callback_query"])
                        continue
                    msg = u.get("message") or u.get("edited_message")
                    if not msg:
                        continue
                    chat_id = str(msg.get("chat", {}).get("id", ""))
                    text = (msg.get("text") or "").strip()
                    if not chat_id or not text:
                        continue
                    if not c.get("chat_id"):
                        # nobody owns this bot yet: only the chat that sends the code shown in ORION's window becomes the owner
                        who = str(msg.get("from", {}).get("first_name") or "you")[:40]
                        if (TG_PAIR["code"] and time.time() < TG_PAIR["until"] and TG_PAIR["wrong"] < 5
                                and str(msg.get("chat", {}).get("type") or "") == "private"
                                and re.sub(r"\D", "", text) == TG_PAIR["code"]):
                            c["chat_id"], c["owner"] = chat_id, who
                            tg_save(c)
                            TG_PAIR["code"] = ""
                            notify("ORION Telegram", "Connected to " + who)
                            try:
                                tg_api(c["token"], "sendMessage", {"chat_id": chat_id, "text":
                                       "Connected. This chat now controls ORION on your Mac. Send a message to try it."})
                            except Exception:
                                pass
                        else:
                            if re.search(r"\d{4,}", text):
                                TG_PAIR["wrong"] += 1                  # five wrong codes and a new one is made
                            if time.time() - _tg_told.get(chat_id, 0) > 60 and len(_tg_told) < 500:
                                _tg_told[chat_id] = time.time()
                                try:
                                    tg_api(c["token"], "sendMessage", {"chat_id": chat_id, "text":
                                           "This bot is not connected yet. On the Mac, open ORION, go to Settings, Telegram, "
                                           "and send me the 6-digit code shown there."})
                                except Exception:
                                    pass
                        continue
                    if chat_id != c["chat_id"]:
                        continue
                    orion_agent.on_tg_message(chat_id, text, msg.get("from", {}).get("first_name", "user"),
                                              msg.get("message_id"))
                continue
        except Exception:
            pass
        time.sleep(2)


def popup_watch():
    """ORION's window is a browser page, which cannot see the Mac's permission popups, so a small helper watches for them
    (orion_popup_watch, built from orion_popup_watch.swift by the installer). It prints "on <owner>" and "off"; the
    agent then says "press Allow in the popup" if it is in the middle of something. Without the helper this is off."""
    exe = os.path.join(ROOT, "orion_popup_watch")
    if not os.path.exists(exe):
        return
    while True:
        try:
            p = subprocess.Popen([exe], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            for line in p.stdout:
                parts = line.split()
                if parts and parts[0] == "on":
                    orion_agent.perm_popup(True, parts[1] if len(parts) > 1 else "")
                elif parts and parts[0] == "off":
                    orion_agent.perm_popup(False)
        except Exception:
            pass
        time.sleep(5)


# ============================================================
#  ROUTINES + SCHEDULER (v2.3 + reflection tick)
# ============================================================
def exec_step(st):
    act = (st.get("action") or "").lower()
    try:
        if act == "open_app":
            subprocess.Popen(["open", "-a", st.get("value", st.get("app", ""))])
            wait_frontmost(st.get("value", st.get("app", "")), tries=8)
            return "open_app ok"
        if act == "open_url":
            u = str(st.get("value", st.get("url", "")) or "")
            if not re.match(r"^https?://", u, re.I):
                return "open_url refused: only http and https links"
            subprocess.Popen(["open", u])
            return "open_url ok"
        if act == "say":
            txt = str(st.get("text", st.get("value", "")))[:500]
            if orion_agent.hud_alive():
                orion_agent.emit("say", text=txt)          # ORION's own voice, through the HUD
            elif not quiet():
                subprocess.Popen(["say", txt])
            return "say ok"
        if act == "command":
            out, err, code = run(st.get("value", st.get("cmd", "")))
            return "command exit %s: %s" % (code, (out or err or "").strip()[:200])
        if act == "volume":
            lvl = max(0, min(100, int(st.get("value", st.get("level", 50)))))
            run('osascript -e "set volume output volume %d"' % lvl)
            return "volume %d ok" % lvl
        if act == "notify":
            notify("ORION Routine", st.get("text", st.get("value", "")))
            return "notify ok"
        if act == "wait":
            time.sleep(min(60, float(st.get("ms", 1000)) / 1000.0))
            return "waited"
        if act in ("ask", "agent", "prompt"):
            # hand the task to the ORION agent itself (all tools, permission gate)
            reply = orion_agent.run_routine_prompt(str(st.get("text", st.get("value", ""))))
            return "ask: " + reply[:200]
        return "unknown step: " + act
    except Exception as e:
        return "step error: " + str(e)


def exec_routine(r):
    try:
        steps = r.get("steps", "[]")
        if isinstance(steps, str):
            steps = json.loads(steps)
        results = [exec_step(st) for st in steps if isinstance(st, dict)]
        log = os.path.expanduser("~/.orion_routine_log.txt")
        with open(log, "a") as f:
            f.write("[%s] routine '%s': %s\n" % (
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"), r.get("name", "?"), " | ".join(results)))
        notify("ORION Routine", "Completed: " + r.get("name", "?"))
    except Exception as e:
        notify("ORION Routine", "Error in " + r.get("name", "?") + ": " + str(e)[:100])


def _hhmm(t):
    """'8:30' -> '08:30' so routines saved without a leading zero still fire."""
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", str(t or ""))
    return "%02d:%s" % (int(m.group(1)), m.group(2)) if m else str(t or "")


def sched_loop():
    tick = 0
    while True:
        try:
            now = datetime.now()
            hhmm = now.strftime("%H:%M")
            day = now.strftime("%a").lower()[:3]
            today = now.strftime("%Y-%m-%d")
            due = []

            def pick(m):
                for r in m.get("routines", []):
                    if _hhmm(r.get("time")) != hhmm:
                        continue
                    days = str(r.get("days", "daily")).lower()
                    if days != "daily":
                        allowed = [d.strip()[:3] for d in days.split(",") if d.strip()]
                        if day not in allowed:
                            continue
                    key = r.get("name", "?") + "|" + today + "|" + hhmm
                    if r.get("_last") == key:
                        continue
                    r["_last"] = key
                    due.append(dict(r))
            if any(_hhmm(r.get("time")) == hhmm for r in mem_load().get("routines", [])):
                mem_update(pick)
            for r in due:
                threading.Thread(target=exec_routine, args=(r,), daemon=True).start()
            tick += 1
            if tick % 40 == 0:  # ~every 10 minutes
                maybe_reflect()
        except Exception:
            pass
        time.sleep(15)


# ============================================================
#  SELF TEST — which permission is missing, and for WHOM
# ============================================================
def host_app_chain():
    """Walk parents to find the .app actually hosting this bridge (TCC target)."""
    apps = []
    pid = os.getpid()
    for _ in range(8):
        try:
            out, _, rc = run("ps -o ppid=,comm= -p %d" % pid, 5)
            if rc != 0 or not out.strip():
                break
            parts = out.strip().split(None, 1)
            ppid, comm = int(parts[0]), (parts[1] if len(parts) > 1 else "")
            if ".app/Contents/MacOS" in comm:
                name = comm.split(".app")[0].split("/")[-1] + ".app"
                if name not in apps:
                    apps.append(name)
            pid = ppid
            if pid <= 1:
                break
        except Exception:
            break
    return apps or ["(no .app host — grant permission to the app that launched the bridge)"]


def selftest():
    res = {"ok": True, "bridge": "ORION Bridge v4.0", "host_apps": host_app_chain()}

    # Accessibility (needed for typing, keystrokes, clicks, AX tree)
    out, err, rc = osa('tell application "System Events" to get name of first application process whose frontmost is true', 10)
    if rc == 0:
        res["accessibility"] = "OK"
    else:
        res["accessibility"] = "MISSING — System Settings > Privacy & Security > Accessibility > add + enable: %s" % res["host_apps"][0]
        res["ok"] = False

    # Screen recording (needed for screenshots / vision). The in-process CG test can pass
    # while screencapture (what screenshots really use) is still denied, so probe that too.
    probe = os.path.join(tempfile.gettempdir(), "orion_probe.jpg")
    try:
        subprocess.run(["screencapture", "-x", "-t", "jpg", probe], capture_output=True, timeout=12)
        cap_ok = os.path.exists(probe) and os.path.getsize(probe) > 0
    except Exception:
        cap_ok = False
    if os.path.exists(probe):
        os.remove(probe)
    if has_screen_recording() and cap_ok:
        res["screen_recording"] = "OK"
    else:
        res["screen_recording"] = "MISSING — System Settings > Privacy & Security > Screen Recording > add + enable: %s" % res["host_apps"][0]

    # Mouse engine (CGEvent) — posting always works; it only lands with Accessibility
    res["mouse_engine"] = "ready (CGEvent)"
    mx, my = mouse_pos()
    res["mouse_pos"] = [mx, my]
    res["screen"] = list(screen_size())

    # Claude brain + voice engine
    try:
        lanes = dict((n, l.status()) for n, l in orion_agent.LANES.items())
        res["claude"] = ("OK - " + ", ".join("%s: %s%s" % (n, v["model"], "" if v["up"] else " (not running)")
                                              for n, v in sorted(lanes.items()))) if orion_agent.claude_bin() else \
            "MISSING - install Claude Code and sign in (claude command not found)"
        v = orion_agent.voice_status()
        res["voice"] = "OK - listening on port %d" % v["port"] if v["up"] else (
            "loading models" if v["loading"] else ("not running: %s" % (v["err"] or "starting")))
        res["apps_indexed"] = len(orion_agent.orion_fast.APPS)
    except Exception as e:
        res["claude"] = "unknown: %s" % e

    # Learning brain state
    m = mem_load()
    res["memory"] = {"facts": len([k for k in m["facts"] if not k.startswith("_")]),
                     "insights": len(m.get("insights", [])),
                     "episodes": episode_count(),
                     "last_reflection": m.get("last_reflection", "never")}
    res["telegram"] = "configured" if tg_load().get("token") else "not configured"
    return res


# ============================================================
#  HTTP SERVER
# ============================================================
class Handler(BaseHTTPRequestHandler):

    def log_message(self, *a):
        pass

    def _own_origins(self):
        return ("http://127.0.0.1:%d" % PORT, "http://localhost:%d" % PORT)

    def _local(self):
        """Refuse anything that is not this Mac talking to itself: a web page on another site (its Origin gives it
        away) or a look-alike host name pointed at 127.0.0.1 (DNS rebinding)."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        origin = self.headers.get("Origin")
        if host in ("127.0.0.1", "localhost") and (not origin or origin in self._own_origins()):
            return True
        self._json({"error": "forbidden"}, 403)
        return False

    def _cors(self):
        origin = self.headers.get("Origin")
        if origin in self._own_origins():          # only ORION's own page may read the answers
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Headers", "content-type, x-orion-token, x-orion-code")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Private-Network", "true")

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        try:
            self.send_response(code)
            self._cors()
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass                            # the caller hung up before the answer was written: nothing to report

    def do_OPTIONS(self):
        if not self._local():
            return
        self.send_response(204)
        self._cors()
        self.end_headers()

    def _auth(self):
        got = self.headers.get("x-orion-code") or self.headers.get("x-orion-token")
        if got == bridge_token():
            return True
        self._json({"error": "bad token"}, 401)
        return False

    def _body(self):
        try:
            raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            return json.loads(raw or b"{}")
        except Exception:
            return {}

    # ---------- GET: ping + tokenized page only ----------
    def do_GET(self):
        if not self._local():
            return
        path = self.path.split("?")[0]
        if path == "/ping":
            return self._json(self.ping_info())
        if path in ("/", "/orion.html", "/index.html"):
            q = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
            k = (q.get("k") or [""])[0]
            try:
                with open(os.path.join(ROOT, "orion.html"), "rb") as f:
                    html = f.read().decode("utf-8", "replace")
            except Exception:
                return self._json({"error": "orion.html not found next to bridge"}, 500)
            if k and k == bridge_token():
                # Serve-time secret handoff: a JSON boot payload injected into
                # <head>. orion.html on disk contains no secrets; only requests
                # bearing the correct ?k= value receive them.
                # API keys stay inside the bridge now; the page only needs the gate.
                boot = json.dumps({"gate": bridge_token(), "voice": orion_agent.VOICE_PORT, "vkey": voice_key(), "version": "4.0"})
                inject = ('<script id="orion-boot" type="application/json">%s</script>' % boot)
                html = html.replace("</head>", inject + "</head>", 1)
            req_log("%s page k_present=%s match=%s injected=%s ua=%s" % (
                datetime.now().strftime("%H:%M:%S"), bool(k),
                k == bridge_token(), ('{"gate":' in html),
                (self.headers.get("User-Agent") or "")[:40]))
            body = html.encode()
            self.send_response(200)
            self._cors()
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        return self._json({"error": "not found"}, 404)

    def do_POST(self):
        if not self._local():
            return
        if self.path == "/ping":
            return self._json(self.ping_info())
        if self.path == "/selftest":
            return self._json(selftest())
        if not self._auth():
            return
        d = self._body()
        if self.path.startswith("/agent"):
            try:
                r = orion_agent.http_route(self.path, d)
            except Exception as e:
                r = {"ok": False, "error": str(e)}
            return self._json(r if r is not None else {"error": "unknown endpoint"}, 200 if r is not None else 404)
        routes = {
            "/run": self.route_run, "/open": self.route_open,
            "/screenshot": self.route_shot, "/sysinfo": self.route_sysinfo,
            "/files": self.route_files, "/volume": self.route_volume,
            "/say": self.route_say, "/memory": self.route_memory,
            "/type": self.route_type, "/key": self.route_key,
            "/click": self.route_click, "/mouse": self.route_mouse,
            "/drag": self.route_drag, "/scroll": self.route_scroll,
            "/click_element": self.route_click_element,
            "/applescript": self.route_applescript,
            "/active": self.route_active, "/ui": self.route_ui,
            "/routines": self.route_routines,
            "/telegram_set": self.route_tg_set, "/telegram_status": self.route_tg_status, "/telegram_clear": self.route_tg_clear,
            "/telegram_fetch": self.route_tg_fetch, "/telegram_send": self.route_tg_send,
            "/mail": self.route_mail,
            "/play": self.route_play,
            "/youtube_search": self.route_youtube_search,
            "/note": self.route_note,
            "/pulse": self.route_pulse,
            "/episode": self.route_episode,
        }
        fn = routes.get(self.path)
        if not fn:
            return self._json({"error": "unknown endpoint"}, 404)
        try:
            self._json(fn(d))
        except Exception as e:
            self._json({"ok": False, "error": str(e)}, 500)

    def ping_info(self):
        return {"ok": True, "name": "ORION Bridge", "version": "4.0", "agent": True,
                "host": os.uname().nodename, "full_access": FULL_ACCESS}

    # ---------- Telegram ----------
    def route_tg_set(self, d):
        supplied = (d.get("token") or "").strip()
        if not supplied:
            return {"ok": False, "error": "empty bot token"}
        try:
            me = tg_api(supplied, "getMe", timeout=15).get("result", {})
        except Exception as e:
            bad = "401" in str(e) or "404" in str(e) or "Unauthorized" in str(e)
            return {"ok": False, "error": "Telegram does not know that token. Copy it again from BotFather, all of it." if bad
                    else "Telegram could not be reached: %s" % str(e)[:120]}
        c = tg_load()
        if c.get("token") != supplied:                 # a different bot: it has no owner yet
            c["chat_id"], c["owner"], c["offset"] = "", "", 0
        c["token"], c["bot"], c["bot_name"] = supplied, me.get("username", ""), me.get("first_name", "")
        tg_save(c)
        return self.route_tg_status({})

    def route_tg_status(self, d):
        c = tg_load()
        out = {"ok": bool(c.get("token")), "paired_chat": c.get("chat_id", ""), "paired": bool(c.get("token") and c.get("chat_id")),
               "bot": c.get("bot", ""), "bot_name": c.get("bot_name", ""), "owner": c.get("owner", "")}
        if out["ok"] and not out["paired"]:
            out["code"] = tg_pair_code()
            out["minutes"] = max(1, int((TG_PAIR["until"] - time.time()) / 60))
        return out

    def route_tg_clear(self, d):
        """Disconnect Telegram: the token and the paired chat are forgotten."""
        tg_save({"token": "", "chat_id": "", "offset": 0})
        TG_PAIR["code"] = ""
        return {"ok": True, "paired": False}

    def route_tg_fetch(self, d):
        return {"ok": True, "messages": []}   # Telegram is handled by the agent in-process now

    def route_tg_send(self, d):
        c = tg_load()
        botkey = c.get("token")
        chat = str(d.get("chat_id") or c.get("chat_id") or "")
        text = str(d.get("text") or "")[:4000]
        if not botkey or not chat or not text:
            return {"ok": False, "error": "telegram not configured or empty text"}
        try:
            tg_api(botkey, "sendMessage", {"chat_id": chat, "text": text})
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ---------- Mail ----------
    def route_mail(self, d):
        code = ('tell application "Mail"\n'
                'set out to ""\n'
                'set unreadMsgs to (messages of inbox whose read status is false)\n'
                'set n to count of unreadMsgs\n'
                'if n > 10 then set n to 10\n'
                'repeat with i from 1 to n\n'
                'set m to item i of unreadMsgs\n'
                'set out to out & "FROM: " & (sender of m) & " | SUBJECT: " & (subject of m) & " | " & linefeed\n'
                'end repeat\n'
                'return (count of unreadMsgs) as text & "|||" & out\n'
                'end tell')
        out, err, rc = osa(code, 30)
        if rc != 0:
            return {"ok": False, "error": (err or "mail not available").strip()[:300]}
        if "|||" in out:
            cnt, listing = out.split("|||", 1)
            return {"ok": True, "unread": cnt.strip(), "list": listing.strip()[:4000]}
        return {"ok": True, "unread": "?", "list": out.strip()[:4000]}

    # ---------- HUD CONTROL PULSE (menu-bar app -> page commands) ----------
    def route_pulse(self, d):
        act = (d.get("action") or "fetch").strip()
        if act == "fetch":
            now = time.time()
            with _pulse_lock:
                out = [x for x in pulse_q if now - x.get("ts", 0) < 60]  # fresh only
                pulse_q.clear()
            return {"ok": True, "actions": out}
        if act == "ack":
            pid = str(d.get("id") or "")
            with _pulse_lock:
                pulse_acked[pid] = time.time()
                pulse_q[:] = [x for x in pulse_q if x.get("id") != pid]
                for k in [k for k, v in pulse_acked.items() if time.time() - v > 600]:
                    pulse_acked.pop(k, None)
            return {"ok": True}
        if act == "status":
            pid = str(d.get("id") or "")
            with _pulse_lock:
                pending = any(x.get("id") == pid for x in pulse_q)
                acked = pid in pulse_acked
            return {"ok": True, "id": pid, "pending": pending, "acked": acked}
        valid = {"listen", "vision", "stop", "wake_on", "wake_off", "mute_on", "mute_off"}
        if act in valid:
            pid = _secrets.token_hex(4)
            with _pulse_lock:
                pulse_q.append({"action": act, "ts": time.time(), "id": pid})
                pulse_q[:] = pulse_q[-10:]
            return {"ok": True, "queued": act, "id": pid, "pending": len(pulse_q)}
        return {"ok": False, "error": "unknown action"}

    # ---------- Learning brain ----------
    def route_episode(self, d):
        log_episode(d.get("user", ""), d.get("reply", ""))
        return {"ok": True, "episodes": episode_count()}

    def route_memory(self, d):
        if d.get("action") == "reflect":
            return run_reflection()   # takes the lock itself, after the slow model call
        with _mem_lock:               # every read-modify-write below is atomic
            return self._route_memory_locked(d)

    def _route_memory_locked(self, d):
        m = mem_load()
        act = d.get("action", "get")
        if act == "set":
            k = slugify(d.get("key", ""))
            if k and d.get("value") is not None:
                m["facts"][k] = str(d.get("value"))
                mem_save(m)
            return {"ok": True}
        if act == "set_all":  # merge — never deletes (that's what delete/clear are for)
            for k, v in (d.get("facts") or {}).items():
                kk = slugify(k)
                if kk:
                    m["facts"][kk] = str(v)
            mem_save(m)
            return {"ok": True}
        if act == "digest":
            mem_digest(d.get("user", ""), d.get("reply", ""))
            return {"ok": True}
        if act == "delete":
            m["facts"].pop(d.get("key", ""), None)
            mem_save(m)
            return {"ok": True}
        if act == "clear":
            m["facts"] = {}
            m["insights"] = []
            m["digest"] = ""
            mem_save(m)
            orion_agent.http_route("/agent_status", {"clear_history": True})
            return {"ok": True}
        if act == "episodes":
            limit = max(1, min(300, int(d.get("limit") or 40)))
            out = []
            try:
                with open(EP_FILE) as f:
                    lines = f.readlines()[-limit:]
                for ln in lines:
                    try:
                        e = json.loads(ln)
                        out.append({"ts": e.get("ts", ""),
                                    "user": str(e.get("user", ""))[:400],
                                    "orion": str(e.get("orion", ""))[:600]})
                    except Exception:
                        pass
            except Exception:
                pass
            return {"ok": True, "episodes": out}
        if act == "del_insight":
            txt = str(d.get("text") or "")
            before = len(m.get("insights", []))
            m["insights"] = [x for x in m.get("insights", []) if x != txt]
            if len(m["insights"]) != before:
                mem_save(m)
            return {"ok": True, "insights": m["insights"]}
        return {"ok": True, "facts": m["facts"], "insights": m.get("insights", []),
                "digest": m.get("digest", "")}

    # ---------- Routines ----------
    def route_routines(self, d):
        with _mem_lock:
            return self._route_routines_locked(d)

    def _route_routines_locked(self, d):
        m = mem_load()
        act = d.get("action", "list")
        if act == "add":
            r = {"name": (d.get("name") or "routine").strip(),
                 "time": _hhmm((d.get("time") or "08:00").strip()),
                 "days": (d.get("days") or "daily").strip(),
                 "steps": d.get("steps", "[]")}
            m.setdefault("routines", [])
            m["routines"] = [x for x in m["routines"] if x.get("name") != r["name"]]
            m["routines"].append(r)
            mem_save(m)
            return {"ok": True, "added": r["name"], "total": len(m["routines"])}
        if act == "delete":
            before = len(m.get("routines", []))
            m["routines"] = [x for x in m.get("routines", []) if x.get("name") != d.get("name")]
            mem_save(m)
            return {"ok": True, "deleted": before - len(m["routines"])}
        return {"ok": True, "routines": [{"name": r.get("name"), "time": r.get("time"),
                                          "days": r.get("days")} for r in m.get("routines", [])]}

    # ---------- Shell ----------
    def route_run(self, d):
        cmd = (d.get("cmd") or "").strip()
        if not cmd:
            return {"error": "empty command"}
        for p in DENY_PATTERNS:
            if re.search(p, cmd):
                return {"error": "refused: catastrophic pattern blocked"}
        if not FULL_ACCESS and not d.get("confirm"):
            if not any(cmd.startswith(p) for p in ALLOW_PREFIXES):
                return {"need_confirm": True}
        out, err, code = run(cmd)
        return {"out": out[-6000:], "err": err[-2000:], "code": code}

    # ---------- Open app / URL ----------
    def route_open(self, d):
        t = (d.get("target") or "").strip()
        if not t:
            return {"error": "empty target"}
        if re.match(r"^(https?|facetime|facetime-audio|music|mailto)://", t) or t.startswith("spotify:"):
            try:
                r = subprocess.run(["open", t], capture_output=True, text=True, timeout=15)
                if r.returncode == 0:
                    return {"ok": True, "opened": t}
                return {"ok": False, "opened": t, "error": (r.stderr or "open failed").strip()}
            except Exception as e:
                return {"ok": False, "opened": t, "error": str(e)}
        last_err = ""
        for cand in (t, t + ".app", t.replace(" ", "")):
            try:
                r = subprocess.run(["open", "-a", cand], capture_output=True, text=True, timeout=15)
                if r.returncode == 0:
                    fm = wait_frontmost(cand)
                    return {"ok": True, "opened": cand, "frontmost": fm}
                last_err = (r.stderr or "").strip()
            except Exception as e:
                last_err = str(e)
        q = re.sub(r"[^A-Za-z0-9 ]", " ", t).strip()
        if q:
            out, _, _ = run('mdfind -name "%s"' % q, 15)
            for line in (out or "").splitlines():
                line = line.strip()
                if line.endswith(".app"):
                    try:
                        r = subprocess.run(["open", line], capture_output=True, text=True, timeout=15)
                        if r.returncode == 0:
                            fm = wait_frontmost(os.path.basename(line)[:-4])
                            return {"ok": True, "opened": line, "frontmost": fm}
                        last_err = (r.stderr or "").strip()
                    except Exception as e:
                        last_err = str(e)
        msg = "app not found: " + t
        if last_err:
            msg = msg + " (" + last_err + ")"
        return {"ok": False, "opened": t, "error": msg}

    # ---------- Screenshot ----------
    def route_shot(self, d=None):
        tag = _secrets.token_hex(4)
        p = os.path.join(tempfile.gettempdir(), "orion_shot_%s.jpg" % tag)
        pp = os.path.join(tempfile.gettempdir(), "orion_shot_%s.png" % tag)
        save_path = None
        if isinstance(d, dict):
            save_path = (d.get("save_path") or "").strip() or None
        try:
            for f in (p, pp):
                if os.path.exists(f):
                    os.remove(f)
            r = subprocess.run(["screencapture", "-x", "-t", "jpg", p],
                               capture_output=True, text=True, timeout=12)
            if r.returncode != 0 or not os.path.exists(p):
                r2 = subprocess.run(["screencapture", "-x", pp],
                                    capture_output=True, text=True, timeout=12)
                if r2.returncode == 0 and os.path.exists(pp):
                    subprocess.run(["sips", "-s", "format", "jpeg", pp, "--out", p],
                                   capture_output=True, timeout=12)
            if not os.path.exists(p):
                return {"ok": False,
                        "error": "screencapture produced no file. Grant Screen Recording to the app running this bridge, then relaunch it."}
            subprocess.run(["sips", "-Z", "1400", p], capture_output=True, timeout=12)
            img_w = img_h = None
            try:
                dims = subprocess.run(["sips", "-g", "pixelWidth", "-g", "pixelHeight", p],
                                      capture_output=True, text=True, timeout=12)
                dout = (dims.stdout or "") + (dims.stderr or "")  # sips may use either stream
                m1 = re.search(r"pixelWidth:\s*(\d+)", dout)
                m2 = re.search(r"pixelHeight:\s*(\d+)", dout)
                if m1 and m2:
                    img_w, img_h = int(m1.group(1)), int(m2.group(1))
            except Exception:
                pass
            sw, sh = screen_size()  # exact logical size (CGDisplayBounds)
            with open(p, "rb") as f:
                data = f.read()
            os.remove(p)
            if pp and os.path.exists(pp):
                os.remove(pp)
            if not data:
                return {"ok": False, "error": "screenshot file was empty"}
            result = {"ok": True, "image": "data:image/jpeg;base64," + base64.b64encode(data).decode(),
                      "img_w": img_w, "img_h": img_h, "screen_w": sw, "screen_h": sh}
            if save_path:
                sp = os.path.expanduser(save_path)
                root, ext = os.path.splitext(sp)
                if ext.lower() not in ('.jpg', '.jpeg', '.png'):
                    sp = sp + '.jpg'
                dd = os.path.dirname(sp)
                if dd and not os.path.isdir(dd):
                    os.makedirs(dd, exist_ok=True)
                with open(sp, 'wb') as f2:
                    f2.write(data)
                result["saved"] = sp
            return result
        except Exception as e:
            return {"ok": False, "error": "screenshot failed: " + str(e)}

    # ---------- System / files ----------
    def route_sysinfo(self, d):
        parts = []
        checks = [("BATTERY", "pmset -g batt"), ("DISK", "df -h /"),
                  ("MEMORY+PROCS", "top -l 1 -n 5 | head -n 14"),
                  ("UPTIME", "uptime"), ("OS", "sw_vers")]
        for label, cmd in checks:
            out, _, _ = run(cmd, 15)
            parts.append(label + ":\n" + (out or "n/a"))
        return {"ok": True, "info": "\n\n".join(parts)[:4000]}

    def route_files(self, d):
        mode = d.get("mode", "list")
        if mode == "find":
            q = str(d.get("query") or "").strip()
            if not q:
                return {"ok": False, "error": "empty query"}
            try:   # argv list: the query can never be interpreted by a shell
                r = subprocess.run(["mdfind", "-limit", "25", q], capture_output=True, text=True, timeout=30)
                return {"ok": True, "result": (r.stdout or r.stderr or "(no matches)")}
            except Exception as e:
                return {"ok": False, "error": str(e)}
        if mode == "read":
            path = os.path.expanduser(d.get("path", ""))
            try:
                with open(path) as f:
                    return {"ok": True, "result": f.read(20000)}
            except Exception as e:
                return {"error": str(e)}
        path = os.path.expanduser(str(d.get("path") or "~"))
        try:
            r = subprocess.run(["ls", "-la", path], capture_output=True, text=True, timeout=20)
            return {"ok": r.returncode == 0, "result": (r.stdout or r.stderr)}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def route_volume(self, d):
        lvl = max(0, min(100, int(d.get("level", 50))))
        out, err, _ = run('osascript -e "set volume output volume %d"' % lvl)
        return {"ok": not err, "level": lvl, "err": err}

    def route_say(self, d):
        txt = (d.get("text") or "").strip()
        if not txt:
            return {"error": "empty text"}
        if not quiet():
            subprocess.Popen(["say", txt[:500]])
        return {"ok": True}

    # ---------- KEYBOARD ----------
    def route_type(self, d):
        return do_type(d.get("text", ""),
                       app=d.get("app"),
                       paste=d.get("paste"),
                       delay_ms=d.get("delay_ms", 0))

    def route_key(self, d):
        combo = (d.get("key") or "").strip().lower()
        if not combo:
            return {"error": "empty key"}
        parts = [p for p in combo.replace(" ", "").split("+") if p]
        mods = [MODMAP[p] for p in parts[:-1] if p in MODMAP]
        key = parts[-1]
        if key in KEYCODES:
            act = "key code %d" % KEYCODES[key]
        else:
            esc = key.replace("\\", "\\\\").replace('"', '\\"')
            act = 'keystroke "%s"' % esc
        if mods:
            act += " using {%s}" % ", ".join(mods)
        out, err, rc = osa('tell application "System Events" to ' + act)
        return {"ok": rc == 0, "err": err.strip()[:500], "key": combo}

    # ---------- MOUSE (CGEvent) ----------
    def route_click(self, d):
        try:
            x = int(float(d.get("x", 0)))
            y = int(float(d.get("y", 0)))
        except Exception:
            return {"ok": False, "error": "bad coords"}
        button = (d.get("button") or "left").lower()
        clicks = int(d.get("clicks") or 1)
        try:
            cg_click(x, y, button=button if button in ("left", "right") else "left", clicks=clicks)
            return {"ok": True, "x": x, "y": y, "button": button, "clicks": clicks}
        except Exception as e:
            return {"ok": False, "error": "click failed: %s (Accessibility needed for the app running this bridge — see /selftest)" % e}

    def route_mouse(self, d):
        if d.get("get"):
            x, y = mouse_pos()
            return {"ok": True, "x": x, "y": y}
        try:
            x = int(float(d.get("x", 0)))
            y = int(float(d.get("y", 0)))
            cg_move(x, y)
            return {"ok": True, "x": x, "y": y}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def route_drag(self, d):
        try:
            x1 = int(float(d.get("from_x", d.get("x1", 0))))
            y1 = int(float(d.get("from_y", d.get("y1", 0))))
            x2 = int(float(d.get("to_x", d.get("x2", 0))))
            y2 = int(float(d.get("to_y", d.get("y2", 0))))
        except Exception:
            return {"ok": False, "error": "bad coords"}
        try:
            cg_drag(x1, y1, x2, y2)
            return {"ok": True, "from": [x1, y1], "to": [x2, y2]}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def route_scroll(self, d):
        direction = (d.get("direction") or "down").lower()
        amount = max(1, min(20, int(d.get("amount") or 3)))
        px = amount * 60
        dy = {"down": -px, "up": px}.get(direction, -px)
        dx = {"left": -px, "right": px}.get(direction, 0)
        try:
            ok = cg_scroll(dy, dx)
            return {"ok": ok, "direction": direction, "amount": amount}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ---------- ACCESSIBILITY ----------
    def route_click_element(self, d):
        """Click a UI element BY NAME — no vision needed. Falls back gracefully."""
        app = (d.get("app") or "").strip() or frontmost_app()
        query = (d.get("name") or d.get("description") or d.get("query") or "").strip()
        if not app:
            return {"ok": False, "not_found": True, "error": "no frontmost app"}
        if not query:
            return {"ok": False, "error": "no element name given"}
        r = ax_query(app, query, "find")
        if not r.get("ok"):
            return {"ok": False, "not_found": True, "error": r.get("error", "ax scan failed")}
        best = r.get("best")
        if not best:
            return {"ok": False, "not_found": True,
                    "error": 'no element matching "%s" in %s — use take_screenshot + click_at instead' % (query, app),
                    "matches": []}
        w = max(1.0, float(best.get("w") or 1))
        h = max(1.0, float(best.get("h") or 1))
        x = int(float(best["x"]) + w / 2.0)
        y = int(float(best["y"]) + h / 2.0)
        try:
            cg_click(x, y)
        except Exception as e:
            return {"ok": False, "error": "found element but click failed: %s" % e,
                    "element": best}
        return {"ok": True, "clicked": {"name": best.get("name"), "role": best.get("role")},
                "at": [x, y], "app": app,
                "alternatives": [m.get("name") for m in r.get("matches", [])[1:4]]}

    def route_ui(self, d):
        app = (d.get("app") or "").strip() or frontmost_app()
        if not app:
            return {"ok": False, "error": "no app"}
        r = ax_query(app, "", "dump")
        if not r.get("ok"):
            return {"ok": False, "result": r.get("error", "accessibility not granted"), "app": app}
        tree = "\n".join(r.get("tree", []))
        if not tree:
            _, _, rc = osa('tell application "System Events" to get name of first application process whose frontmost is true', 8)
            hint = "" if rc == 0 else " (the tree came back empty — Accessibility permission is probably missing for this host; see /selftest)"
            return {"ok": True, "app": app, "result": "no elements visible" + hint}
        return {"ok": True, "app": app, "result": ("ROLES | names | @position\n" + tree)[:3500]}

    def route_active(self, d):
        app = frontmost_app()
        title, _, _ = osa('tell application "System Events" to get name of front window of (first application process whose frontmost is true)')
        return {"ok": True, "app": app or "unknown", "title": (title or "").strip()}

    def route_applescript(self, d):
        code = (d.get("code") or "").strip()
        if not code:
            return {"error": "empty applescript"}
        out, err, rc = osa(code.splitlines(), 60)
        return {"ok": rc == 0, "out": out[-4000:], "err": err[-1500:]}

    # ---------- MEDIA ----------
    def route_youtube_search(self, d):
        """Resolve a YouTube search to the FIRST video (id + title + watch url).
        Deterministic: parses the results page — no clicking, no vision needed."""
        q = (d.get("query") or "").strip()
        if not q:
            return {"ok": False, "error": "empty query"}
        url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(q)
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Safari/605.1.15",
            "Accept-Language": "en-US,en;q=0.9"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                html = r.read().decode("utf-8", "replace")
        except Exception as e:
            return {"ok": False, "error": "search fetch failed: %s" % e}
        ids = re.findall(r'"videoRenderer":\{"videoId":"([\w-]{11})"', html)
        if not ids:
            return {"ok": False, "error": "no video results parsed (consent wall or empty query)"}
        vid = ids[0]
        title = ""
        m = re.search(r'"videoRenderer":\{"videoId":"' + re.escape(vid) +
                      r'".{0,400}?"title":\{"runs":\[\{"text":"([^"]{3,140})"', html, re.S)
        if m:
            title = m.group(1)
        return {"ok": True, "video_id": vid, "title": title,
                "watch_url": "https://www.youtube.com/watch?v=" + vid}

    def route_note(self, d):
        """Create a new note in the Notes app.
        Primary: direct AppleScript (instant, background-safe, verifiable).
        Fallback: open Notes -> Cmd+N -> type (keystroke flow)."""
        text = str(d.get("text") or "").strip()
        title = str(d.get("title") or "").strip()
        if not text and not title:
            return {"ok": False, "error": "nothing to write"}
        body_plain = "\n".join(x for x in ([title] if title else []) + [text] if x)

        def _html(s):
            return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

        parts = []
        if title:
            parts.append(_html(title))
        parts.append(_html(text).replace("\n", "<br>"))
        html_body = "<br>".join(p for p in parts if p)

        # ---- primary: AppleScript (works even when Notes is in the background)
        esc = html_body.replace("\\", "\\\\").replace('"', '\\"')
        code = ('tell application "Notes"\n'
                'set n to make new note with properties {body:"' + esc + '"}\n'
                'return name of n\n'
                'end tell')
        out, err, rc = osa(code, 60)
        if rc == 0 and (out or "").strip():
            return {"ok": True, "note": out.strip()[:120], "method": "applescript"}

        # ---- fallback: keystroke flow
        try:
            subprocess.Popen(["open", "-a", "Notes"])
            wait_frontmost("Notes", tries=14)
            time.sleep(0.8)
            osa('tell application "System Events" to key code 53', 10)  # dismiss any advisory popover
            time.sleep(0.3)
            out2, err2, rc2 = osa('tell application "System Events" to keystroke "n" using {command down}', 15)
            if rc2 != 0:
                return {"ok": False, "error": "could not create a new note (Cmd+N failed): " + (err2 or "").strip()[:200],
                        "hint": "make sure Notes is unlocked and the Accessibility permission is granted (see /selftest)"}
            time.sleep(1.1)
            res = do_type(body_plain, paste=(len(body_plain) > 240 or "\n" in body_plain))
            if not res.get("ok"):
                return {"ok": False, "error": res.get("error", "typing failed"), "hint": res.get("hint", "")}
            return {"ok": True, "typed": body_plain[:160], "method": res.get("method")}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def route_play(self, d):
        service = (d.get("service") or "music").lower()
        q = (d.get("query") or "").strip()
        if not q:
            return {"ok": False, "error": "empty query"}
        if service == "music":
            esc = esc_as(q)
            code = ('tell application "Music"\n'
                    'set hits to (search playlist "Library" for "' + esc + '")\n'
                    'if (count of hits) > 0 then\n'
                    'play item 1 of hits\n'
                    'return "PLAYING: " & (name of item 1 of hits)\n'
                    'else\n'
                    'return "NO_RESULTS"\n'
                    'end if\n'
                    'end tell')
            out, err, rc = osa(code, 45)
            if rc == 0 and out.strip().startswith("PLAYING:"):
                return {"ok": True, "service": "music", "now_playing": out.strip()[9:].strip()}
            if out.strip() == "NO_RESULTS":
                return {"ok": False, "error": "no match in Music library", "fallback": "spotify"}
            return {"ok": False, "error": (err or "Music search failed").strip()[:250], "fallback": "spotify"}
        if service == "spotify":
            try:
                r = subprocess.run(["open", "-a", "Spotify"], capture_output=True, text=True, timeout=10)
                if r.returncode != 0:
                    return {"ok": False, "error": "Spotify not installed", "fallback": "youtube"}
            except Exception:
                return {"ok": False, "error": "Spotify not installed", "fallback": "youtube"}
            time.sleep(1.2)
            uri = "spotify:search:" + urllib.parse.quote(q)
            try:
                subprocess.Popen(["open", uri])
                return {"ok": True, "service": "spotify", "opened": "search: " + q,
                        "note": "Spotify search is open — ORION can click the first result next (click_element or vision)"}
            except Exception as e:
                return {"ok": False, "error": str(e), "fallback": "youtube"}
        return {"ok": False, "error": "unknown service " + service}


def open_hud(launch):
    """The HUD in its own chromeless app window (orion_hud.sh); a plain browser tab only if that fails."""
    sh = os.path.join(ROOT, "orion_hud.sh")
    try:
        if os.path.exists(sh) and subprocess.call(["/bin/bash", sh], timeout=20) == 0:
            return
    except Exception:
        pass
    webbrowser.open(launch)


if __name__ == "__main__":
    url = "http://127.0.0.1:" + str(PORT)
    launch = url + "/?k=" + urllib.parse.quote(bridge_token())

    # single-instance guard: if a bridge already answers, just open its UI
    import socket as _socket
    _busy = False
    try:
        _s = _socket.create_connection(("127.0.0.1", PORT), timeout=1.5)
        _s.close()
        _busy = True
    except Exception:
        _busy = False
    if _busy:
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/ping" % PORT, timeout=3) as _r:
                _ours = b"ORION Bridge" in _r.read()
        except Exception:
            _ours = False
        if not _ours:
            print("Port %d is used by another program, so ORION cannot start. Quit that program, "
                  "or start ORION with ORION_PORT set to a free port." % PORT)
            raise SystemExit(1)
        print("ORION Bridge already running on port %d: opening the interface." % PORT)
        if AUTO_OPEN:
            open_hud(launch)
        raise SystemExit(0)

    for _p in (MEM_FILE, EP_FILE, TG_FILE, KEYS_FILE, os.path.join(STATE_DIR, ".orion_agent.json"),
               os.path.expanduser("~/.orion_bridge.log"), os.path.expanduser("~/.orion_dev_restart.json"),
               os.path.expanduser("~/.orion_dev_restart.log"), "/tmp/orion_requests.log"):
        try:
            if os.path.isfile(_p) and os.stat(_p).st_uid == os.getuid():
                os.chmod(_p, 0o600)     # files written by older versions were readable by other accounts
        except Exception:
            pass
    print("=" * 54)
    print("  ORION BRIDGE v4.0 - FULL MAC CONTROL + CLAUDE AGENT")
    print("  URL     : " + url + "  (open orion.app; the access token is never printed)")
    print("  ACCESS  : " + ("FULL SYSTEM + GUI AUTOMATION" if FULL_ACCESS else "ALLOWLIST"))
    print("  MEMORY  : " + MEM_FILE)
    print("  EPISODES: " + EP_FILE)
    print("  KEYS    : " + KEYS_FILE + " (chmod 600)")
    print("  SCREEN  : %dx%d logical, mouse engine ready" % (SCREEN_W, SCREEN_H))
    print("=" * 54)
    if AUTO_OPEN:
        threading.Timer(1.2, lambda: open_hud(launch)).start()
    orion_agent.attach(sys.modules[__name__])
    threading.Thread(target=sched_loop, daemon=True).start()
    if not NO_TELEGRAM:
        threading.Thread(target=tg_loop, daemon=True).start()
    threading.Thread(target=popup_watch, daemon=True).start()
    ThreadingHTTPServer.allow_reuse_address = True
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
