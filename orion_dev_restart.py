#!/usr/bin/env python3
# ============================================================
#  ORION DEV RESTART — apply a developer-mode change safely
#  + started detached by orion_agent.py after a dev reply
#  + checks the Python files compile on /usr/bin/python3 (3.9),
#      restarts the bridge, waits for it to answer healthy
#  + if either step fails: restores the files from the run's
#      backup folder, restarts again and records what broke
#  Usage: orion_dev_restart.py <backup run dir or "">
#  Python 3.9 compatible, stdlib only.
# ============================================================
import json, os, shutil, subprocess, sys, time, urllib.request

DIR = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.expanduser("~/.orion_dev_restart.json")
LOG = os.path.expanduser("~/.orion_bridge.log")
PY = ["orionbridge.py", "orion_agent.py", "orion_mcp.py", "orion_fast.py", "orion_remote.py"]
PORT = os.environ.get("ORION_PORT", "8765")


def log(msg):
    print("[%s] %s" % (time.strftime("%F %T"), msg), flush=True)


def compile_errors():
    errs = []
    for f in PY:
        p = os.path.join(DIR, f)
        try:
            with open(p) as fh:
                compile(fh.read(), p, "exec")
        except SyntaxError as e:
            errs.append("%s line %s: %s" % (f, e.lineno, e.msg))
        except Exception as e:
            errs.append("%s: %s" % (f, e))
    return errs


def healthy():
    """The bridge answers /ping and the agent answers /agent_status."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:%s/ping" % PORT, timeout=3) as r:
            if b"true" not in r.read():
                return False
        with open(os.path.expanduser("~/.orion_keys.json")) as f:
            tok = json.load(f).get("bridge_token", "")
        req = urllib.request.Request("http://127.0.0.1:%s/agent_status" % PORT, data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json", "x-orion-token": tok})
        with urllib.request.urlopen(req, timeout=5) as r:
            return bool(json.loads(r.read()).get("ok"))
    except Exception:
        return False


def bridge_pids():
    # -a: this script is started by the bridge, and pgrep/pkill skip their own ancestors by default
    out = subprocess.run(["pgrep", "-a", "-f", "orion" "bridge.py"], stdout=subprocess.PIPE, universal_newlines=True).stdout
    return set(int(p) for p in out.split())


def restart():
    old = bridge_pids()
    subprocess.call(["pkill", "-a", "-f", "orion" "bridge.py"])
    for _ in range(10):
        if not (bridge_pids() & old):
            break
        time.sleep(0.5)
    time.sleep(1)
    # --env reaches the app (a plain env= does not): the window is already open and reconnects by itself
    subprocess.call(["/usr/bin/open", "--env", "ORION_NO_OPEN=1", "-a", os.path.join(DIR, "orion.app")])
    for _ in range(40):
        time.sleep(1)
        if (bridge_pids() - old) and healthy():   # a NEW bridge answers, not the old one
            return True
    return False


def log_tail(n=15):
    try:
        with open(LOG, errors="replace") as f:
            return "".join(f.readlines()[-n:])
    except Exception:
        return ""


def restore(run_dir):
    try:
        with open(os.path.join(run_dir, "run.json")) as f:
            run = json.load(f)
    except Exception:
        return []
    done = []
    for f in run.get("files", []):
        if f.get("backup") and os.path.isfile(f["backup"]):
            shutil.copy2(f["backup"], f["path"])
        elif not f.get("backup") and os.path.isfile(f["path"]):
            os.remove(f["path"])
        done.append(f["path"])
    run["undone"], run["rolled_back"] = time.time(), True
    with open(os.path.join(run_dir, "run.json"), "w") as f:
        json.dump(run, f, indent=1)
    return done


def notify(text):
    subprocess.call(["/usr/bin/osascript", "-e", 'display notification "%s" with title "ORION"' % text.replace('"', "'")])


def main():
    run_dir = sys.argv[1] if len(sys.argv) > 1 else ""
    time.sleep(4)   # let the HUD receive and speak the reply first
    errs = compile_errors()
    if not errs:
        log("restarting the bridge")
        if restart():
            log("healthy")
            with open(OUT, "w") as f:
                json.dump({"ts": time.time(), "status": "ok", "run": run_dir}, f)
            return
        detail = "The bridge did not come back healthy. End of ~/.orion_bridge.log:\n" + log_tail()
    else:
        detail = "Syntax errors: " + "; ".join(errs)
    log("FAILED: " + detail[:300])
    restored = restore(run_dir) if run_dir else []
    ok = restart()
    status = "rolled_back" if restored and ok else "failed"
    log("%s (restored %d files, bridge %s)" % (status, len(restored), "up" if ok else "DOWN"))
    with open(OUT, "w") as f:
        json.dump({"ts": time.time(), "status": status, "detail": detail[-2000:], "restored": restored,
                   "run": run_dir}, f)
    if not ok:
        notify("ORION could not restart after a developer change. Check ~/.orion_dev_restart.log")


if __name__ == "__main__":
    main()
