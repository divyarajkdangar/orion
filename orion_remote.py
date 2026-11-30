#!/usr/bin/env python3
# ============================================================
#  ORION REMOTE v4.0 - control another Mac (the Mac mini)
#  + Transport is SSH over the private Tailscale network:
#      encrypted, key based, nothing new listens on either Mac
#  + If ORION's bridge is running on the other Mac, every Mac
#      tool works there too (apps, typing, clicking, screenshots,
#      AppleScript): calls are posted to ITS bridge on ITS
#      localhost through the SSH connection
#  + Without a bridge there, shell, apps, files, volume and
#      status still work over plain SSH
#  + One SSH connection is kept open and reused, so a command
#      costs tens of milliseconds, not a new login each time
#  Config: ~/.orion_remote.json (written by pair_mac_mini.sh)
#  Python 3.9 compatible, stdlib only.
# ============================================================
import json, os, re, shlex, subprocess, threading, time

CONF_FILE = os.path.expanduser("~/.orion_remote.json")
DEFAULT_KEY = os.path.expanduser("~/.ssh/orion_ed25519")
DEFAULTS = {"mini": {"name": "Mac mini", "host": "", "user": "", "port": 22, "bridge_port": 8765,
                     "key": DEFAULT_KEY}}

# route method on the bridge Handler -> HTTP path on the other Mac's bridge
ROUTES = {"route_run": "/run", "route_open": "/open", "route_shot": "/screenshot", "route_sysinfo": "/sysinfo",
          "route_files": "/files", "route_volume": "/volume", "route_type": "/type", "route_key": "/key",
          "route_click": "/click", "route_mouse": "/mouse", "route_drag": "/drag", "route_scroll": "/scroll",
          "route_click_element": "/click_element", "route_applescript": "/applescript", "route_active": "/active",
          "route_ui": "/ui", "route_play": "/play", "route_youtube_search": "/youtube_search", "route_note": "/note",
          "route_mail": "/mail"}

# Runs ON the other Mac: reads its own bridge token and posts stdin to its own bridge. No quotes of the single kind.
POSTER = ('import sys,json,os,urllib.request\n'
          'd=sys.stdin.buffer.read()\n'
          't=json.load(open(os.path.expanduser("~/.orion_keys.json")))["bridge_token"]\n'
          'r=urllib.request.Request("http://127.0.0.1:%s%s"%(sys.argv[2],sys.argv[1]),data=d,method="POST",'
          'headers={"Content-Type":"application/json","x-orion-token":t})\n'
          'sys.stdout.write(urllib.request.urlopen(r,timeout=float(sys.argv[3])).read().decode())\n')

_lock = threading.RLock()
_nodes = {}


def load_conf():
    try:
        with open(CONF_FILE) as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("nodes"), dict):
            return d
    except Exception:
        pass
    return {"nodes": {}}


def save_conf(d):
    tmp = CONF_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, CONF_FILE)


class Node(object):
    def __init__(self, nid, conf):
        self.id = nid
        c = dict(DEFAULTS.get(nid, {}))
        c.update(conf or {})
        self.conf = c
        self.name = c.get("name") or nid
        self._status = None
        self._status_ts = 0.0
        self._bridge = None          # None = not checked yet; True / False
        self._bridge_ts = 0.0

    # ---- transport ----
    def local(self):
        return bool(self.conf.get("local"))          # test node: "remote" commands run on this Mac

    def paired(self):
        if self.local():
            return True
        return bool(self.conf.get("user") and self.conf.get("host") and os.path.exists(
            os.path.expanduser(self.conf.get("key") or DEFAULT_KEY)))

    def _argv(self, command):
        if self.local():
            return ["/bin/sh", "-c", command]
        c = self.conf
        return ["/usr/bin/ssh", "-i", os.path.expanduser(c.get("key") or DEFAULT_KEY), "-p", str(c.get("port") or 22),
                "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", "-o", "StrictHostKeyChecking=accept-new",
                "-o", "ControlMaster=auto", "-o", "ControlPath=" + os.path.expanduser("~/.ssh/orion-cm-%C"),
                "-o", "ControlPersist=600", "-o", "ServerAliveInterval=20", "-o", "ServerAliveCountMax=2",
                "%s@%s" % (c["user"], c["host"]), command]

    def run(self, command, timeout=60, stdin=None):
        """Run a shell command on the other Mac. Returns (stdout, stderr, exit code)."""
        if not self.paired():
            return "", "not paired", 255
        try:
            r = subprocess.run(self._argv(command), input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               timeout=timeout)
            return r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace"), r.returncode
        except subprocess.TimeoutExpired:
            return "", "timed out after %ds" % timeout, 124
        except Exception as e:
            return "", str(e), 255

    # ---- the other Mac's ORION bridge ----
    def bridge_up(self, max_age=20):
        if self._bridge is not None and time.time() - self._bridge_ts < max_age:
            return self._bridge
        out, err, rc = self.run("curl -s -m 3 http://127.0.0.1:%d/ping" % int(self.conf.get("bridge_port") or 8765), 12)
        self._bridge, self._bridge_ts = (rc == 0 and '"ok": true' in out), time.time()
        return self._bridge

    def bridge(self, path, payload, timeout=60):
        """POST to the other Mac's bridge on its own localhost, through SSH. Returns the parsed JSON."""
        cmd = "/usr/bin/python3 -c %s %s %d %d" % (shlex.quote(POSTER), shlex.quote(path),
                                                    int(self.conf.get("bridge_port") or 8765), int(timeout))
        out, err, rc = self.run(cmd, timeout + 10, stdin=json.dumps(payload or {}).encode())
        if rc != 0:
            self._bridge = None
            return {"ok": False, "error": "%s bridge call failed: %s" % (self.name, (err or out).strip()[-200:])}
        try:
            return json.loads(out)
        except Exception:
            return {"ok": False, "error": "%s bridge sent an unreadable answer" % self.name}

    # ---- status ----
    def status(self, max_age=30):
        with _lock:
            if self._status and time.time() - self._status_ts < max_age:
                return self._status
        c = self.conf
        st = {"id": self.id, "name": self.name, "host": c.get("host"), "user": c.get("user") or None,
              "paired": self.paired(), "online": False, "bridge": False, "detail": ""}
        if not st["paired"]:
            st["detail"] = "not paired yet: run pair_mac_mini.sh once"
        else:
            out, err, rc = self.run("hostname; sw_vers -productVersion; uptime", 12)
            if rc == 0:
                lines = out.strip().splitlines()
                st.update(online=True, hostname=lines[0] if lines else "", macos=lines[1] if len(lines) > 1 else "",
                          uptime=(lines[2].strip() if len(lines) > 2 else ""))
                st["bridge"] = bool(self.bridge_up(0))
                st["detail"] = "connected" + ("" if st["bridge"] else " (ORION is not running there: shell, apps and "
                                                                       "files work; screen and keyboard control need it)")
            else:
                st["detail"] = "cannot connect: " + (err.strip().splitlines()[-1] if err.strip() else "no answer")
        with _lock:
            self._status, self._status_ts = st, time.time()
        return st


class RemoteAPI(object):
    """Looks like the bridge Handler (route_* methods) but acts on another Mac."""

    def __init__(self, node):
        self.node = node

    def __getattr__(self, name):
        if not name.startswith("route_"):
            raise AttributeError(name)
        node = self.node

        def call(d=None):
            d = d or {}
            if name in ROUTES and node.bridge_up():
                return node.bridge(ROUTES[name], d, 90 if name in ("route_run", "route_shot", "route_click_element") else 45)
            return _plain(node, name, d)
        return call


def _plain(node, name, d):
    """The same call without a bridge on the other Mac: plain SSH, for the routes where that is possible."""
    if name == "route_run":
        cmd = str(d.get("cmd") or "").strip()
        if not cmd:
            return {"error": "empty command"}
        out, err, rc = node.run(cmd, 120)
        return {"out": out[-6000:], "err": err[-2000:], "code": rc}
    if name == "route_open":
        t = str(d.get("target") or "").strip()
        if not t:
            return {"error": "empty target"}
        if re.match(r"^[a-z][a-z0-9+.-]*:", t, re.I):
            out, err, rc = node.run("open %s" % shlex.quote(t), 20)
        else:
            out, err, rc = node.run("open -a %s" % shlex.quote(t), 20)
        return {"ok": rc == 0, "opened": t, "frontmost": False, "error": err.strip()[:200]}
    if name == "route_sysinfo":
        out, err, rc = node.run("echo \"host: $(hostname)\"; echo \"macOS: $(sw_vers -productVersion)\"; uptime; "
                                "df -h / | tail -1; vm_stat | head -5; ps -Ao pcpu,comm -r | head -6", 20)
        return {"info": out or err}
    if name == "route_files":
        mode = d.get("mode")
        if mode == "find":
            out, err, rc = node.run("mdfind -name %s | head -25" % shlex.quote(str(d.get("query") or "")), 25)
            return {"ok": rc == 0, "result": out.strip() or "none"}
        if mode == "list":
            out, err, rc = node.run("ls -la %s | head -80" % _path(d.get("path") or "~"), 20)
            return {"ok": rc == 0, "result": out, "error": err.strip()[:200]}
        if mode == "read":
            out, err, rc = node.run("head -c 12000 %s" % _path(d.get("path") or ""), 20)
            return {"ok": rc == 0, "result": out, "error": err.strip()[:200]}
        return {"ok": False, "error": "unknown file mode"}
    if name == "route_volume":
        lvl = max(0, min(100, int(d.get("level", 50))))
        out, err, rc = node.run("osascript -e 'set volume output volume %d'" % lvl, 15)
        return {"ok": rc == 0, "level": lvl, "err": err.strip()[:200]}
    if name == "route_applescript":
        out, err, rc = node.run("osascript -e %s" % shlex.quote(str(d.get("code") or "")), 40)
        return {"ok": rc == 0, "out": out.strip(), "err": err.strip()[:300]}
    return {"ok": False, "error": "ORION is not running on the %s, so screen, mouse and keyboard control are not available "
                                  "there. Open orion.app on it. Shell commands, apps, files and volume still work." % node.name,
            "err": "ORION is not running on the %s" % node.name}


def _path(p):
    p = str(p or "")
    if p.startswith("~/"):
        return "~/" + shlex.quote(p[2:])
    return "~" if p == "~" else shlex.quote(p)


def reload():
    with _lock:
        _nodes.clear()
        conf = load_conf()["nodes"]
        for nid in set(list(DEFAULTS) + list(conf)):
            _nodes[nid] = Node(nid, conf.get(nid))
    return list(_nodes)


def node(nid="mini"):
    with _lock:
        if not _nodes:
            reload()
        return _nodes.get(nid)


def nodes():
    with _lock:
        if not _nodes:
            reload()
        return dict(_nodes)


def resolve(text):
    """Which node does a spoken name mean? 'mac mini', 'the mini', 'mini' -> the mini node."""
    t = str(text or "").lower()
    for n in nodes().values():
        if n.id in t or n.name.lower() in t:
            return n
    return node("mini") if re.search(r"\bmini\b", t) else None
