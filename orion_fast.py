#!/usr/bin/env python3
# ============================================================
#  ORION INSTANT COMMANDS v4.0
#  Simple, unambiguous requests are done right here with no AI
#  call: open / quit / switch apps, volume, media keys, time,
#  date, battery, websites, searches, timers, window shortcuts.
#  Anything that does not match a pattern exactly falls through
#  to Claude, so this can only make ORION faster, never dumber.
#  + App index: every installed app with spoken aliases, so
#      "open chrome" or "launch vs code" resolves instantly
#  Python 3.9 compatible, stdlib only.
# ============================================================
import difflib, json, os, plistlib, re, subprocess, threading, time
from datetime import datetime

APP_DIRS = ["/Applications", "/Applications/Utilities", "/System/Applications", "/System/Applications/Utilities",
            "/System/Library/CoreServices", "/System/Library/CoreServices/Applications",
            os.path.expanduser("~/Applications"), "/Applications/Setapp"]
CORE_KEEP = {"Finder", "Siri", "Screen Sharing", "Archive Utility", "Directory Utility", "Wireless Diagnostics",
             "Ticket Viewer", "About This Mac", "Keychain Access", "Screen Time", "Folder Actions Setup"}
STATS_FILE = os.path.expanduser("~/.orion_apps.json")     # how often each app was opened by voice (tie-breaker)

# spoken name -> app name. Checked before the fuzzy match.
ALIASES = {
    "chrome": "Google Chrome", "google chrome": "Google Chrome", "brave": "Brave Browser", "edge": "Microsoft Edge",
    "word": "Microsoft Word", "excel": "Microsoft Excel", "powerpoint": "Microsoft PowerPoint",
    "outlook": "Microsoft Outlook", "teams": "Microsoft Teams", "onenote": "Microsoft OneNote",
    "vs code": "Visual Studio Code", "vscode": "Visual Studio Code", "code": "Visual Studio Code",
    "visual studio": "Visual Studio Code", "terminal": "Terminal", "iterm": "iTerm", "settings": "System Settings",
    "system settings": "System Settings", "system preferences": "System Settings", "preferences": "System Settings",
    "app store": "App Store", "appstore": "App Store", "calculator": "Calculator", "calendar": "Calendar",
    "messages": "Messages", "imessage": "Messages", "mail": "Mail", "email": "Mail", "notes": "Notes",
    "reminders": "Reminders", "photos": "Photos", "music": "Music", "apple music": "Music", "itunes": "Music",
    "maps": "Maps", "facetime": "FaceTime", "face time": "FaceTime", "finder": "Finder", "safari": "Safari",
    "preview": "Preview", "activity monitor": "Activity Monitor", "task manager": "Activity Monitor",
    "text edit": "TextEdit", "textedit": "TextEdit", "quicktime": "QuickTime Player", "quick time": "QuickTime Player",
    "photoshop": "Adobe Photoshop", "premiere": "Adobe Premiere Pro", "illustrator": "Adobe Illustrator",
    "after effects": "Adobe After Effects", "lightroom": "Adobe Lightroom", "acrobat": "Adobe Acrobat",
    "whatsapp": "WhatsApp", "what's app": "WhatsApp", "whats app": "WhatsApp", "telegram": "Telegram",
    "discord": "Discord", "slack": "Slack", "zoom": "zoom.us", "spotify": "Spotify", "notion": "Notion",
    "claude": "Claude", "chatgpt": "ChatGPT", "chat gpt": "ChatGPT", "xcode": "Xcode", "x code": "Xcode",
    "docker": "Docker", "figma": "Figma", "obs": "OBS", "vlc": "VLC", "steam": "Steam", "tailscale": "Tailscale",
    "screenshot": "Screenshot", "voice memos": "Voice Memos", "stocks": "Stocks", "weather": "Weather",
    "clock": "Clock", "contacts": "Contacts", "books": "Books", "podcasts": "Podcasts", "tv": "TV",
    "shortcuts": "Shortcuts", "freeform": "Freeform", "passwords": "Passwords", "disk utility": "Disk Utility",
    "font book": "Font Book", "console": "Console", "automator": "Automator", "script editor": "Script Editor",
    "numbers": "Numbers", "pages": "Pages", "keynote": "Keynote", "garageband": "GarageBand", "garage band": "GarageBand",
    "imovie": "iMovie", "i movie": "iMovie", "final cut": "Final Cut Pro", "logic": "Logic Pro",
    "davinci": "DaVinci Resolve", "resolve": "DaVinci Resolve", "cap cut": "CapCut", "capcut": "CapCut",
    "virtualbox": "VirtualBox", "virtual box": "VirtualBox", "clean my mac": "CleanMyMac", "cleanmymac": "CleanMyMac",
}
SITES = {
    "youtube": "https://www.youtube.com", "google": "https://www.google.com", "gmail": "https://mail.google.com",
    "github": "https://github.com", "reddit": "https://www.reddit.com", "twitter": "https://x.com", "x": "https://x.com",
    "netflix": "https://www.netflix.com", "wikipedia": "https://www.wikipedia.org", "google maps": "https://maps.google.com",
    "whatsapp web": "https://web.whatsapp.com", "instagram": "https://www.instagram.com", "facebook": "https://www.facebook.com",
    "linkedin": "https://www.linkedin.com", "amazon": "https://www.amazon.com", "google drive": "https://drive.google.com",
    "drive": "https://drive.google.com", "google docs": "https://docs.google.com", "google sheets": "https://sheets.google.com",
    "google calendar": "https://calendar.google.com", "tradingview": "https://www.tradingview.com",
    "trading view": "https://www.tradingview.com", "twitch": "https://www.twitch.tv", "tiktok": "https://www.tiktok.com",
    "chat gpt": "https://chatgpt.com", "claude ai": "https://claude.ai", "perplexity": "https://www.perplexity.ai",
    "hacker news": "https://news.ycombinator.com", "prime video": "https://www.primevideo.com",
    "youtube music": "https://music.youtube.com", "google photos": "https://photos.google.com",
    "outlook web": "https://outlook.live.com", "canva": "https://www.canva.com", "shopify": "https://admin.shopify.com",
}
SAY_SITE = {"youtube": "YouTube", "github": "GitHub", "linkedin": "LinkedIn", "tiktok": "TikTok", "chat gpt": "ChatGPT",
            "tradingview": "TradingView", "trading view": "TradingView", "youtube music": "YouTube Music", "x": "X",
            "whatsapp web": "WhatsApp Web", "claude ai": "Claude", "hacker news": "Hacker News"}
FOLDERS = {"downloads": "~/Downloads", "download": "~/Downloads", "desktop": "~/Desktop", "documents": "~/Documents",
           "document": "~/Documents", "home": "~", "home folder": "~", "applications": "/Applications",
           "pictures": "~/Pictures", "movies": "~/Movies", "music folder": "~/Music", "trash": "~/.Trash",
           "orion folder": "~/Desktop/orion", "icloud": "~/Library/Mobile Documents/com~apple~CloudDocs",
           "icloud drive": "~/Library/Mobile Documents/com~apple~CloudDocs"}

_lock = threading.RLock()
APPS = {}            # normalised name -> {"name": display name, "path": bundle path}
_names = []          # normalised names, for fuzzy matching
_built = [0.0]
_stats = {}


def norm(s):
    s = str(s or "").lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9+ ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _bundle_names(path):
    """Display names an app may be called by: file name, CFBundleDisplayName, CFBundleName."""
    out = [os.path.basename(path)[:-4]]
    try:
        with open(os.path.join(path, "Contents", "Info.plist"), "rb") as f:
            p = plistlib.load(f)
        for k in ("CFBundleDisplayName", "CFBundleName"):
            v = p.get(k)
            if isinstance(v, str) and v.strip() and v.strip() not in out:
                out.append(v.strip())
    except Exception:
        pass
    return out


def build_index(force=False):
    """Scan the app folders. About 50 ms; redone every 10 minutes or on a miss."""
    with _lock:
        if not force and APPS and time.time() - _built[0] < 600:
            return len(APPS)
        found = {}
        for d in APP_DIRS:
            try:
                names = os.listdir(d)
            except Exception:
                continue
            for n in sorted(names):
                p = os.path.join(d, n)
                if n.endswith(".app"):
                    if d.startswith("/System/Library/CoreServices") and n[:-4] not in CORE_KEEP:
                        continue
                    for disp in _bundle_names(p):
                        k = norm(disp)
                        if k and k not in found:
                            found[k] = {"name": os.path.basename(p)[:-4], "path": p}
                elif os.path.isdir(p) and not n.startswith(".") and d in ("/Applications", os.path.expanduser("~/Applications")):
                    try:                                    # one level of vendor folders (Adobe..., Microsoft...)
                        for m in os.listdir(p):
                            if m.endswith(".app"):
                                q = os.path.join(p, m)
                                for disp in _bundle_names(q):
                                    k = norm(disp)
                                    if k and k not in found:
                                        found[k] = {"name": m[:-4], "path": q}
                    except Exception:
                        pass
        APPS.clear()
        APPS.update(found)
        del _names[:]
        _names.extend(sorted(APPS))
        _built[0] = time.time()
        try:
            with open(STATS_FILE) as f:
                s = json.load(f)
            if isinstance(s, dict):
                _stats.clear()
                _stats.update(s)
        except Exception:
            pass
        return len(APPS)


def _bump(name):
    with _lock:
        _stats[name] = int(_stats.get(name, 0)) + 1
        try:
            tmp = STATS_FILE + ".tmp"
            with open(tmp, "w") as f:
                json.dump(_stats, f)
            os.replace(tmp, STATS_FILE)
        except Exception:
            pass


def find_app(spoken, retry=True):
    """Resolve what the user said to an installed app. Returns {"name", "path"} or None.
    Exact and alias matches first; a fuzzy match only when it is clearly the best one."""
    build_index()
    q = norm(spoken)
    q = re.sub(r"^(the|my|a|an) ", "", q)
    q = re.sub(r" (app|application|program)$", "", q)
    if not q or len(q) > 40:
        return None
    with _lock:
        if q in APPS:
            return APPS[q]
        al = ALIASES.get(q)
        if al:
            k = norm(al)
            if k in APPS:
                return APPS[k]
            hits = [n for n in _names if n.startswith(k)]         # "Adobe Photoshop" -> "adobe photoshop 2026"
            if hits:
                return APPS[sorted(hits, key=len)[0]]
        compact = q.replace(" ", "")
        for n in _names:
            if n.replace(" ", "") == compact:
                return APPS[n]
        # vendor prefix dropped ("photoshop" -> "adobe photoshop 2026") or version suffix ("xcode" -> "xcode 26")
        subs = [n for n in _names if len(q) >= 4 and (n.startswith(q + " ") or n.endswith(" " + q) or (" " + q + " ") in n)]
        if subs:
            subs.sort(key=lambda n: (-int(_stats.get(APPS[n]["name"], 0)), len(n)))
            if len(subs) == 1 or len(subs[0]) < len(subs[1]) or _stats.get(APPS[subs[0]]["name"]):
                return APPS[subs[0]]
        if len(q) >= 4:
            close = difflib.get_close_matches(q, _names, n=2, cutoff=0.84)
            if close and (len(close) == 1 or difflib.SequenceMatcher(None, q, close[0]).ratio() -
                          difflib.SequenceMatcher(None, q, close[1]).ratio() > 0.06):
                return APPS[close[0]]
    if retry and time.time() - _built[0] > 20:      # maybe it was installed a minute ago
        build_index(force=True)
        return find_app(spoken, retry=False)
    return None


def app_names(limit=400):
    build_index()
    with _lock:
        seen, out = set(), []
        for k in _names:
            n = APPS[k]["name"]
            if n not in seen:
                seen.add(n)
                out.append(n)
        return out[:limit]


# ------------------------------------------------------------
#  small system helpers (all local, all fast)
# ------------------------------------------------------------
def _sh(args, timeout=8):
    try:
        r = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=timeout)
        return (r.stdout or "").strip(), (r.stderr or "").strip(), r.returncode
    except Exception as e:
        return "", str(e), 1


def _osa(script, timeout=8):
    return _sh(["/usr/bin/osascript", "-e", script], timeout)


def hud_browser():
    """The browser that runs ORION's own window (orion_hud.sh starts it with its own profile), if that window is open."""
    try:
        pids = subprocess.run(["pgrep", "-f", "--", "--user-data-dir=" + os.path.expanduser("~/.orion_hud_profile")],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True, timeout=3).stdout.split()
        if not pids:
            return None
        exe = subprocess.run(["ps", "-o", "comm=", "-p", pids[0]], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             universal_newlines=True, timeout=3).stdout.strip()
        m = re.search(r"/([^/]+)\.app/Contents/MacOS/", exe)
        return m.group(1) if m else None
    except Exception:
        return None


def running_apps():
    out, _, rc = _osa('tell application "System Events" to get name of (processes where background only is false)')
    return [x.strip() for x in out.split(",") if x.strip()] if rc == 0 else []


def frontmost():
    out, _, rc = _osa('tell application "System Events" to get name of first process whose frontmost is true')
    return out if rc == 0 else ""


def get_volume():
    out, _, rc = _osa("output volume of (get volume settings)")
    try:
        return int(out)
    except Exception:
        return None


def set_volume(level):
    level = max(0, min(100, int(level)))
    _osa("set volume output volume %d" % level)
    return level


MEDIA_JS = r'''
ObjC.import("Cocoa");
function run(argv) {
  var key = {play: 16, next: 17, previous: 18}[argv[0]];
  if (key === undefined) return "bad";
  [0xa, 0xb].forEach(function (state) {            // key down, key up
    var ev = $.NSEvent.otherEventWithTypeLocationModifierFlagsTimestampWindowNumberContextSubtypeData1Data2(
      14, $.NSMakePoint(0, 0), state << 8, 0, 0, 0, 8, (key << 16) | (state << 8), -1);
    $.CGEventPost(0, ev.CGEvent);
  });
  return "ok";
}
'''


def media_key(which):
    """Hardware media key (play/pause, next, previous): works for Music, Spotify, YouTube, anything playing."""
    path = os.path.join(os.environ.get("TMPDIR") or "/tmp", "orion_media.js")
    try:
        if not os.path.exists(path):
            with open(path, "w") as f:
                f.write(MEDIA_JS)
    except Exception:
        pass
    out, err, rc = _sh(["/usr/bin/osascript", "-l", "JavaScript", path, which], 6)
    return rc == 0 and out.strip() == "ok"


def battery():
    out, _, _ = _sh(["/usr/bin/pmset", "-g", "batt"], 4)
    m = re.search(r"(\d+)%;\s*([a-z ]+);", out)
    if not m:
        return None
    pct, st = int(m.group(1)), m.group(2).strip()
    t = re.search(r"(\d+):(\d+) remaining", out)
    left = ""
    if t and st == "discharging":
        h, mi = int(t.group(1)), int(t.group(2))
        left = ", about %s left" % (("%d hour%s" % (h, "" if h == 1 else "s")) + (" %d minutes" % mi if mi else "") if h
                                    else "%d minutes" % mi)
    plug = "AC Power" in out
    return "Battery is at %d percent%s%s." % (pct, ", charging" if st == "charging" or (plug and pct < 100) else
                                              (", plugged in" if plug else ""), left)


def say_time():
    n = datetime.now()
    h = n.hour % 12 or 12
    if n.minute:
        return "It's %d:%02d %s" % (h, n.minute, "a.m." if n.hour < 12 else "p.m.")
    return "It's %d o'clock %s." % (h, "in the morning" if n.hour < 12 else ("in the afternoon" if n.hour < 18 else "at night"))


def say_date():
    n = datetime.now()
    d = n.day
    suf = "th" if 10 <= d % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(d % 10, "th")
    return "It's %s, %s %d%s, %d." % (n.strftime("%A"), n.strftime("%B"), d, suf, n.year)


# ------------------------------------------------------------
#  the matcher
# ------------------------------------------------------------
LEAD = re.compile(r"^(?:(?:hey|hi|ok|okay|yo)\s+)?(?:orion|oreon|orian)[\s,.!]*|^(?:can|could|would|will) you (?:please )?|"
                  r"^please\s+|^(?:i want you to|i need you to|i'd like you to|go ahead and|just|quickly|now)\s+", re.I)
TAIL = re.compile(r"(?:[\s,]+(?:please|for me|now|right now|real quick|quickly|thanks|thank you|orion))+$", re.I)
NUM_WORDS = {"zero": 0, "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
             "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30,
             "forty": 40, "forty five": 45, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
             "hundred": 100, "a hundred": 100, "one hundred": 100, "half": 50, "full": 100, "max": 100, "maximum": 100}
KEYS = {   # phrase -> (shortcut, what to say)
    "new tab": ("cmd+t", "New tab."), "open a new tab": ("cmd+t", "New tab."), "close tab": ("cmd+w", "Closed."),
    "close this tab": ("cmd+w", "Closed."), "close the tab": ("cmd+w", "Closed."), "close window": ("cmd+w", "Closed."),
    "close this window": ("cmd+w", "Closed."), "close the window": ("cmd+w", "Closed."),
    "new window": ("cmd+n", "New window."), "reopen tab": ("cmd+shift+t", "Reopened."),
    "reopen closed tab": ("cmd+shift+t", "Reopened."), "next tab": ("ctrl+tab", ""), "previous tab": ("ctrl+shift+tab", ""),
    "go back": ("cmd+[", ""), "go forward": ("cmd+]", ""), "refresh": ("cmd+r", "Refreshed."),
    "reload": ("cmd+r", "Refreshed."), "refresh the page": ("cmd+r", "Refreshed."), "reload the page": ("cmd+r", "Refreshed."),
    "full screen": ("ctrl+cmd+f", ""), "fullscreen": ("ctrl+cmd+f", ""), "exit full screen": ("ctrl+cmd+f", ""),
    "minimize": ("cmd+m", ""), "minimize this": ("cmd+m", ""), "minimize the window": ("cmd+m", ""),
    "minimize window": ("cmd+m", ""), "hide this": ("cmd+h", ""), "hide this app": ("cmd+h", ""),
    "copy": ("cmd+c", "Copied."), "copy that": ("cmd+c", "Copied."), "paste": ("cmd+v", "Pasted."),
    "paste that": ("cmd+v", "Pasted."), "undo": ("cmd+z", "Undone."), "undo that": ("cmd+z", "Undone."),
    "redo": ("cmd+shift+z", "Redone."), "select all": ("cmd+a", "Selected."), "save": ("cmd+s", "Saved."),
    "save this": ("cmd+s", "Saved."), "save it": ("cmd+s", "Saved."), "zoom in": ("cmd+=", ""), "zoom out": ("cmd+-", ""),
    "press enter": ("enter", ""), "hit enter": ("enter", ""), "press return": ("enter", ""),
    "press escape": ("esc", ""), "press tab": ("tab", ""), "press space": ("space", ""),
    "page down": ("pagedown", ""), "page up": ("pageup", ""), "spotlight": ("cmd+space", ""),
    "open spotlight": ("cmd+space", ""), "mission control": ("ctrl+up", ""), "show desktop": ("f11", ""),
    "switch app": ("cmd+tab", ""), "switch apps": ("cmd+tab", ""), "find": ("cmd+f", ""),
    "print": ("cmd+p", ""), "print this": ("cmd+p", ""),
}
HUD_TITLES = ("orion",)      # a key shortcut never goes to ORION's own window


def _num(s):
    s = str(s or "").strip().lower().replace("%", "").replace(" percent", "")
    if re.match(r"^\d+(\.\d+)?$", s):
        return float(s)
    if s in NUM_WORDS:
        return float(NUM_WORDS[s])
    parts = s.split()
    if len(parts) == 2 and parts[0] in NUM_WORDS and parts[1] in NUM_WORDS and NUM_WORDS[parts[0]] >= 20:
        return float(NUM_WORDS[parts[0]] + NUM_WORDS[parts[1]])
    return None


def clean(text):
    t = str(text or "").strip()
    t = re.sub(r"[.!?,;:]+$", "", t).strip()
    for _ in range(3):
        n = LEAD.sub("", t).strip()
        n = TAIL.sub("", n).strip()
        if n == t:
            break
        t = n
    return re.sub(r"\s+", " ", t)


class Fast(object):
    """Bound to the bridge at startup: api = route_* methods, agent = orion_agent module."""

    def __init__(self, api, agent):
        self.api, self.agent = api, agent
        self.last_reply = ""

    # ---- helpers ----
    def _hud_in_front(self):
        try:
            r = self.api.route_active({})
            return any(h in str(r.get("title") or "").lower() for h in HUD_TITLES)
        except Exception:
            return False

    def _open_app(self, app):
        r = subprocess.run(["/usr/bin/open", "-a", app["path"]], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if r.returncode == 0:
            _bump(app["name"])
        return r.returncode == 0

    def _open_url(self, url):
        return subprocess.run(["/usr/bin/open", url], stdout=subprocess.PIPE, stderr=subprocess.PIPE).returncode == 0

    def _split(self, s):
        return [p.strip() for p in re.split(r"\s*(?:,| and | plus | then )\s*", s) if p.strip()]

    # ---- the rules. Each returns spoken text ("" = done, say nothing) or None (not mine). ----
    def handle(self, text, busy=False):
        raw = str(text or "").strip()
        if not raw or len(raw) > 140 or "\n" in raw:
            return None
        t = clean(raw)
        low = t.lower()
        if not low:
            return None
        for fn in (self.r_time, self.r_volume, self.r_media, self.r_keys, self.r_system, self.r_timer,
                   self.r_web, self.r_browser, self.r_apps, self.r_folder, self.r_misc):
            try:
                out = fn(low, t)
            except Exception:
                out = None
            if out is not None:
                if out:
                    self.last_reply = out
                return out
        return None

    def r_time(self, low, t):
        if re.match(r"^(what(?:'s| is)? (?:the )?time(?: is it)?(?: now| right now)?|what time is it(?: now| right now)?|"
                    r"time|tell me the time|current time|do you (?:have|know) the time)$", low):
            return say_time()
        if re.match(r"^(what(?:'s| is)? (?:the |today'?s )?date(?: today)?|what day is it(?: today)?|"
                    r"what(?:'s| is) today'?s? date|what(?:'s| is) today|today'?s date|which day is it)$", low):
            return say_date()
        if re.match(r"^(battery|battery (?:level|status|percentage|percent|life)|what(?:'s| is) (?:the|my) battery(?: level| at| percentage)?|"
                    r"how much battery(?: (?:do i have|is left|left))?|how(?:'s| is) (?:the|my) battery)$", low):
            return battery() or None
        return None

    def r_volume(self, low, t):
        m = re.match(r"^(?:set |turn |put |change |make )?(?:the |my )?(?:volume|sound|audio)(?: level)?(?: (?:up|down))? (?:to |at )?"
                     r"([a-z0-9 ]+?)(?: ?%| percent)?$", low)
        if m and m.group(1) not in ("up", "down", "on", "off"):
            n = _num(m.group(1))
            if n is not None and 0 <= n <= 100:
                return "Volume %d." % set_volume(n)
            return None
        if re.match(r"^(?:volume up|turn (?:it|the volume|the sound) up|turn up(?: the volume| the sound)?|louder|make it louder|"
                    r"increase (?:the )?volume|raise (?:the )?volume|a (?:bit|little) louder)$", low):
            v = get_volume()
            return None if v is None else "Volume %d." % set_volume(v + (10 if "bit" not in low and "little" not in low else 5))
        if re.match(r"^(?:volume down|turn (?:it|the volume|the sound) down|turn down(?: the volume| the sound)?|quieter|"
                    r"make it quieter|lower (?:the )?volume|decrease (?:the )?volume|reduce (?:the )?volume|softer|"
                    r"a (?:bit|little) quieter)$", low):
            v = get_volume()
            return None if v is None else "Volume %d." % set_volume(v - (10 if "bit" not in low and "little" not in low else 5))
        if re.match(r"^(?:max(?:imum)? volume|full volume|volume (?:to )?(?:max|maximum|full)|turn (?:it|the volume) all the way up)$", low):
            return "Volume %d." % set_volume(100)
        if re.match(r"^(?:mute (?:the )?(?:sound|volume|audio|speakers?|mac|computer|system)|silence (?:the )?(?:mac|computer|sound))$", low):
            _osa("set volume with output muted")
            return ""
        if re.match(r"^(?:unmute (?:the )?(?:sound|volume|audio|speakers?|mac|computer|system))$", low):
            _osa("set volume without output muted")
            return "Sound is back on."
        if re.match(r"^(?:what(?:'s| is) the volume(?: at)?|volume level|how loud is it)$", low):
            v = get_volume()
            return None if v is None else "Volume is at %d percent." % v
        return None

    def r_media(self, low, t):
        if re.match(r"^(?:pause|pause (?:it|this|that|the (?:music|song|video|track|audio|podcast|playback))|stop (?:the )?(?:music|song|"
                    r"video|playback)|pause playback)$", low):
            return "" if media_key("play") else None
        if re.match(r"^(?:play|resume|continue playing|resume (?:it|the (?:music|song|video|playback))|unpause|"
                    r"play (?:it|the (?:music|song|video)))$", low):
            return "" if media_key("play") else None
        if re.match(r"^(?:next|skip|next (?:song|track|one|video)|skip (?:this|it|this (?:song|track|one)|the song|song|track)|"
                    r"play (?:the )?next(?: (?:song|track|one))?)$", low):
            return "" if media_key("next") else None
        if re.match(r"^(?:previous|previous (?:song|track|one)|last (?:song|track)|go back (?:a|one) (?:song|track)|"
                    r"play (?:the )?previous(?: (?:song|track|one))?|play that again|restart (?:the|this) song)$", low):
            return "" if media_key("previous") else None
        return None

    def r_keys(self, low, t):
        k = KEYS.get(low) or KEYS.get(re.sub(r"^(?:do a|do|hit|press) ", "", low))
        m = re.match(r"^scroll (up|down)(?: (a lot|more|a bit|a little|to the (?:top|bottom)))?$", low)
        ty = re.match(r"^type (?:out |in )?(.+)$", t, re.I)
        if not (k or m or ty):
            return None
        if self._hud_in_front():
            return None          # ORION's own window is in front: let Claude pick the right app
        if k:
            r = self.api.route_key({"key": k[0]})
            return k[1] if r.get("ok") else None
        if m:
            how = m.group(2) or ""
            if "top" in how or "bottom" in how:
                r = self.api.route_key({"key": "cmd+up" if "top" in how else "cmd+down"})
                return "" if r.get("ok") else None
            amt = 12 if how in ("a lot", "more") else (3 if how in ("a bit", "a little") else 6)
            r = self.api.route_scroll({"direction": m.group(1), "amount": amt})
            return "" if r.get("ok") else None
        txt = ty.group(1).strip()
        q = re.match(r'^["\u201c\'](.+)["\u201d\']$', txt)
        if q:
            txt = q.group(1)                 # type "exactly this"
        elif len(txt.split()) > 6:
            return None                      # "type a short email to my landlord saying..." is a request for Claude
        if len(txt) > 120:
            return None
        r = self.api.route_type({"text": txt})
        return "" if r.get("ok") else None

    def r_system(self, low, t):
        if re.match(r"^(?:lock (?:the |my |this )?(?:screen|mac|computer|laptop)|lock it)$", low):
            r = self.api.route_key({"key": "ctrl+cmd+q"})
            return "" if r.get("ok") else None
        if re.match(r"^(?:(?:turn off|sleep|put) (?:the |my )?(?:display|screen|monitor)(?: to sleep| off)?|screen off|display off)$", low):
            _sh(["/usr/bin/pmset", "displaysleepnow"])
            return ""
        if re.match(r"^(?:take a screenshot|screenshot|take screenshot|capture (?:the|my) screen|screenshot (?:this|that|the screen)|"
                    r"grab a screenshot|save a screenshot)$", low):
            name = "~/Desktop/Screenshot %s.jpg" % datetime.now().strftime("%Y-%m-%d at %H.%M.%S")
            r = self.api.route_shot({"save_path": name})
            return "Screenshot saved to your desktop." if r.get("saved") else None
        m = re.match(r"^(?:(?:turn|switch) (on|off) dark mode|(?:turn|switch) dark mode (on|off)|dark mode (on|off)|"
                     r"(enable|disable) dark mode|(?:switch to|use|go to|turn on) (dark|light) mode|(dark|light) mode|toggle dark mode)$", low)
        if m:
            g = [x for x in m.groups() if x]
            want = None if not g else ("true" if g[0] in ("on", "enable", "dark") else "false")
            if want is None:
                _osa('tell application "System Events" to tell appearance preferences to set dark mode to not dark mode')
                return "Done."
            _osa('tell application "System Events" to tell appearance preferences to set dark mode to %s' % want)
            return "Dark mode on." if want == "true" else "Light mode on."
        m = re.match(r"^(?:brightness (up|down)|(?:turn|make) (?:the )?(?:brightness|screen|display) (up|down|brighter|dimmer)|"
                     r"(brighter|dimmer)|(increase|decrease|raise|lower|reduce) (?:the )?brightness)$", low)
        if m:
            g = [x for x in m.groups() if x][0]
            up = g in ("up", "brighter", "increase", "raise")
            _osa('tell application "System Events" to key code %d' % (144 if up else 145))
            _osa('tell application "System Events" to key code %d' % (144 if up else 145))
            return ""
        m = re.match(r"^(?:turn |switch )?(?:(on|off) (?:the )?wi-?fi|(?:the )?wi-?fi (on|off))$", low)
        if m:
            on = (m.group(1) or m.group(2)) == "on"
            dev, _, _ = _sh(["/bin/sh", "-c", "networksetup -listallhardwareports | awk '/Wi-Fi/{getline; print $2}'"])
            _sh(["/usr/sbin/networksetup", "-setairportpower", dev or "en0", "on" if on else "off"])
            return "Wi-Fi is on." if on else "Wi-Fi is off. I can't reach Claude until it's back on, but simple commands still work."
        if re.match(r"^(?:show (?:me )?(?:the )?desktop|hide (?:everything|all windows|all))$", low):
            r = self.api.route_key({"key": "f11"})
            return "" if r.get("ok") else None
        return None

    def r_timer(self, low, t):
        m = re.match(r"^(?:set|start|create|put) (?:a |an |the )?(?:timer|alarm|countdown) (?:for |of )?([a-z0-9 ]+?) "
                     r"(seconds?|secs?|minutes?|mins?|hours?|hrs?)(?: (?:from now|timer))?$", low) or \
            re.match(r"^(?:timer|countdown) (?:for )?([a-z0-9 ]+?) (seconds?|secs?|minutes?|mins?|hours?|hrs?)$", low) or \
            re.match(r"^([a-z0-9 ]+?) (seconds?|secs?|minutes?|mins?|hours?|hrs?) timer$", low)
        if m:
            n = _num(m.group(1))
            if n is None or n <= 0:
                return None
            unit = m.group(2)[0]
            mins = n / 60.0 if unit == "s" else (n * 60.0 if unit == "h" else n)
            word = "second" if unit == "s" else ("hour" if unit == "h" else "minute")
            self.agent.t_reminder(None, {"label": "Your %g %s timer is done" % (n, word), "minutes": mins})
            return "Timer set for %g %s%s." % (n, word, "" if n == 1 else "s")
        m = re.match(r"^remind me (?:in|after) ([a-z0-9 ]+?) (seconds?|secs?|minutes?|mins?|hours?|hrs?) (?:to|that|about) (.+)$", low) or \
            re.match(r"^remind me (?:to|that|about) (.+) (?:in|after) ([a-z0-9 ]+?) (seconds?|secs?|minutes?|mins?|hours?|hrs?)$", low)
        if m:
            g = m.groups()
            if _num(g[0]) is not None:
                n, unit, label = _num(g[0]), g[1][0], g[2]
            else:
                label, n, unit = g[0], _num(g[1]), g[2][0]
            if n is None or n <= 0:
                return None
            mins = n / 60.0 if unit == "s" else (n * 60.0 if unit == "h" else n)
            word = "second" if unit == "s" else ("hour" if unit == "h" else "minute")
            label = re.sub(r"\bmy\b", "your", label).strip()
            self.agent.t_reminder(None, {"label": label[:1].upper() + label[1:], "minutes": mins})
            return "Okay, I'll remind you in %g %s%s." % (n, word, "" if n == 1 else "s")
        return None

    def r_web(self, low, t):
        m = re.match(r"^(?:google|search google for|google search for|search on google for|look up on google|search the web for) (.+)$", low)
        if m:
            q = m.group(1).strip()
            return ("Searching Google for %s." % q) if self._open_url(
                "https://www.google.com/search?q=" + _q(q)) else None
        m = re.match(r"^(?:search youtube for|youtube search for|search on youtube for|look up on youtube|find on youtube) (.+)$", low)
        if m:
            q = m.group(1).strip()
            return ("Searching YouTube for %s." % q) if self._open_url(
                "https://www.youtube.com/results?search_query=" + _q(q)) else None
        m = re.match(r"^(?:open|go to|visit|pull up|bring up|show me|take me to|launch|navigate to) (?:the )?(?:website )?"
                     r"((?:https?://)?[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/\S*)?)$", low)
        if m:
            url = m.group(1)
            url = url if url.startswith("http") else "https://" + url
            return ("Opening %s." % re.sub(r"^https?://(www\.)?", "", url).split("/")[0]) if self._open_url(url) else None
        return None

    def _site(self, name):
        """A spoken site ("youtube", "github.com") -> (label, url), or None."""
        name = re.sub(r"^(?:the )?(?:website |site )?", "", name.strip())
        name = re.sub(r"(?: website| site| page|\.com page)$", "", name)
        if name in SITES:
            return (SAY_SITE.get(name) or name.title()), SITES[name]
        if re.match(r"^(?:https?://)?[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/\S*)?$", name):
            url = name if name.startswith("http") else "https://" + name
            return re.sub(r"^https?://(www\.)?", "", url).split("/")[0], url
        return None

    def r_browser(self, low, t):
        """"open safari and go to youtube", "go to github.com in chrome", "open chrome and search for flights"."""
        app_s = site_s = query = None
        m = re.match(r"^(?:open|launch|start|use) (.+?) (?:and|then|to) (?:go to|open|visit|load|pull up|navigate to|show me) (.+)$", low)
        if m:
            app_s, site_s = m.group(1), m.group(2)
        else:
            m = re.match(r"^(?:open|launch|start|use) (.+?) (?:and|then|to) (?:search(?: for| google for)?|google|look up) (.+)$", low)
            if m:
                app_s, query = m.group(1), m.group(2)
            else:
                m = re.match(r"^(?:open|go to|visit|pull up|show me|load) (.+?) (?:in|on|with|using) (.+)$", low)
                if m:
                    site_s, app_s = m.group(1), m.group(2)
        if not app_s:
            return None
        app = find_app(app_s)
        if not app or not re.search(r"safari|chrome|brave|firefox|edge|arc|opera|vivaldi|browser", app["name"].lower()):
            return None
        if query:
            label, url = "a search for " + query, "https://www.google.com/search?q=" + _q(query)
        else:
            hit = self._site(site_s)
            if not hit:
                return None
            label, url = hit
        r = subprocess.run(["/usr/bin/open", "-a", app["path"], url], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if r.returncode != 0:
            return None
        _bump(app["name"])
        return "Opening %s in %s." % (label, app["name"].replace("Google ", "").replace(" Browser", ""))

    def r_apps(self, low, t):
        m = re.match(r"^(?:open|launch|start|run|bring up|pull up|fire up|load|show me|show|boot up|open up|start up|go to|switch to|"
                     r"take me to|focus on|focus|bring back|jump to)(?: up)? (.+)$", low)
        if m:
            target = m.group(1).strip()
            verb_go = low.startswith(("go to", "switch to", "take me to", "focus", "jump to", "bring back"))
            parts = self._split(target)
            if not parts or len(parts) > 4:
                return None
            plan = []
            for p in parts:
                p2 = re.sub(r"^(?:the|my|a|an) ", "", p)
                p2 = re.sub(r" (?:app|application|website|site|page)$", "", p2)
                app = find_app(p2)
                site = SITES.get(p2)
                if app and not (site and p.endswith(("website", "site", "page"))):
                    plan.append(("app", app))
                elif site:
                    plan.append(("url", (p2, site)))
                else:
                    return None          # something I do not know: Claude decides
            said = []
            for kind, v in plan:
                if kind == "app":
                    if not self._open_app(v):
                        return None
                    said.append(v["name"])
                else:
                    if not self._open_url(v[1]):
                        return None
                    said.append(SAY_SITE.get(v[0]) or v[0].title())
            if len(said) == 1:
                return ("Switching to %s." if verb_go else "Opening %s.") % said[0]
            return "Opening %s and %s." % (", ".join(said[:-1]), said[-1])
        m = re.match(r"^(?:quit|close|exit|kill|shut down|terminate|end|stop) (?:the |my )?(.+?)(?: app| application)?$", low)
        if m:
            target = m.group(1).strip()
            if target in ("it", "this", "that", "this app", "everything", "all apps", "all", "tab", "window", "the tab",
                          "the window", "music", "the music", "the video", "the song", "talking", "listening"):
                return None
            parts = self._split(target)
            if not parts or len(parts) > 4:
                return None
            apps = []
            for p in parts:
                app = find_app(re.sub(r"^(?:the|my) ", "", p))
                if not app:
                    return None
                apps.append(app)
            run = [r.lower() for r in running_apps()]
            hud = (hud_browser() or "").lower()
            done, missing = [], []
            for app in apps:
                if app["name"].lower() in ("finder", "orion"):
                    return None
                if hud and app["name"].lower() == hud:
                    return ("My own window runs in %s, so I won't quit it: that would close me too. "
                            "Close its other windows instead." % app["name"])
                if app["name"].lower() not in run:
                    missing.append(app["name"])
                    continue
                _osa('tell application "%s" to quit' % app["name"].replace('"', ""), 10)
                done.append(app["name"])
            if done and not missing:
                return "Closed %s." % (done[0] if len(done) == 1 else ", ".join(done[:-1]) + " and " + done[-1])
            if done:
                return "Closed %s. %s wasn't running." % (" and ".join(done), " and ".join(missing))
            return "%s isn't running." % " and ".join(missing)
        m = re.match(r"^hide (?:the |my )?(.+?)(?: app)?$", low)
        if m:
            app = find_app(m.group(1))
            if not app:
                return None
            _osa('tell application "System Events" to set visible of process "%s" to false' % app["name"].replace('"', ""))
            return ""
        return None

    def r_folder(self, low, t):
        m = re.match(r"^(?:open|show|show me|go to|bring up|pull up) (?:the |my )?(.+?)(?: folder| directory)?$", low)
        if not m:
            return None
        key = m.group(1).strip()
        path = FOLDERS.get(key) or FOLDERS.get(key + " folder")
        if not path:
            return None
        p = os.path.expanduser(path)
        if not os.path.isdir(p):
            return None
        return ("Opening %s." % key.title()) if self._open_url(p) else None

    def r_misc(self, low, t):
        if re.match(r"^(?:repeat that|say that again|repeat|come again|what did you say|say it again|pardon|sorry what)$", low):
            return self.last_reply or self.agent.last_reply_text() or None
        return None


def _q(s):
    try:
        from urllib.parse import quote
    except Exception:
        return s
    return quote(s)
