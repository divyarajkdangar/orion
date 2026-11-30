#!/usr/bin/env python3
# ============================================================
#  ORION MCP SERVER v4.0 - ORION's tools, offered to Claude
#  + Started by each long-lived Claude process ("lane") once,
#      over stdio; ORION_LANE names the process so the bridge
#      knows which request a tool call belongs to
#      (developer mode's one-shot runs pass ORION_JOB instead)
#  + Every call goes back to the bridge (/agent_mcp), so the
#      permission gate, duplicate guard and untrusted-data
#      fencing in orion_agent.py still apply
#  + Screenshots come back as real images, so Claude sees the
#      screen itself instead of asking a free vision model
#  + approve: the --permission-prompt-tool for ORION's browser
#      (risky web actions wait for the user's YES/NO)
#  Python 3.9 compatible, stdlib only.
# ============================================================
import json, os, sys, urllib.request

BRIDGE = "http://127.0.0.1:%s/agent_mcp" % os.environ.get("ORION_PORT", "8765")
TOKEN = os.environ.get("ORION_TOKEN", "")
JOB = os.environ.get("ORION_JOB", "")
DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # this Mac to itself: never through a configured proxy
LANE = os.environ.get("ORION_LANE", "")


APPROVE = {"name": "approve", "description": "Internal: ORION's permission check for browser actions. Never call it yourself.",
           "inputSchema": {"type": "object", "properties": {"tool_name": {"type": "string"}, "input": {"type": "object"},
                                                             "tool_use_id": {"type": "string"}}, "required": ["tool_name"]}}


def bridge(op, **kw):
    body = dict(kw, op=op, job=JOB, lane=LANE)
    req = urllib.request.Request(BRIDGE, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-orion-token": TOKEN})
    # long timeout: a call may wait up to 2 minutes for the user's YES/NO
    with DIRECT.open(req, timeout=400) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def reply(mid, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": mid}
    if error:
        msg["error"] = error
    else:
        msg["result"] = result
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def handle(m):
    method, mid = m.get("method"), m.get("id")
    if mid is None:
        return   # notification (initialized, cancelled...)
    if method == "initialize":
        ver = (m.get("params") or {}).get("protocolVersion") or "2025-06-18"
        return reply(mid, {"protocolVersion": ver, "capabilities": {"tools": {}},
                           "serverInfo": {"name": "orion", "version": "4.0"}})
    if method == "ping":
        return reply(mid, {})
    if method == "tools/list":
        try:
            return reply(mid, {"tools": (bridge("list").get("tools") or []) + [APPROVE]})
        except Exception as e:
            return reply(mid, error={"code": -32603, "message": "bridge unreachable: %s" % e})
    if method == "tools/call":
        p = m.get("params") or {}
        if p.get("name") == "approve":
            # claude -p --permission-prompt-tool: decide on a browser action that is not pre-allowed
            a = p.get("arguments") or {}
            try:
                r = bridge("approve", tool=a.get("tool_name"), input=a.get("input") or {})
            except Exception as e:
                r = {"behavior": "deny", "message": "ORION bridge unreachable: %s" % e}
            if r.get("behavior") == "allow":
                r["updatedInput"] = a.get("input") or {}
            return reply(mid, {"content": [{"type": "text", "text": json.dumps(r)}]})
        try:
            r = bridge("call", name=p.get("name"), args=p.get("arguments") or {})
        except Exception as e:
            r = {"content": [{"type": "text", "text": "FAILED: bridge unreachable: %s" % e}], "isError": True}
        return reply(mid, r)
    reply(mid, error={"code": -32601, "message": "method not found: %s" % method})


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            m = json.loads(line)
        except Exception:
            continue
        try:
            handle(m)
        except Exception as e:
            if m.get("id") is not None:
                reply(m["id"], error={"code": -32603, "message": str(e)})


if __name__ == "__main__":
    main()
