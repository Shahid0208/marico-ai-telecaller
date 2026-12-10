"""Voice demo server (stdlib only).

    python server.py            -> http://localhost:8000

The browser does speech-to-text and text-to-speech (Web Speech API, Chrome/Edge),
so the prototype needs no telephony account. In production the same /api/turn
contract sits behind a telephony + streaming STT/TTS gateway (see docs).
"""
from __future__ import annotations

import json
import os
import threading
import traceback
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from agent import llm_available, make_agent
from agent.data import ROOT, get_data
from agent.i18n import SPEECH_CODES
from agent.logic import call_plan
from agent.order import OUT_DIR
from agent.rule_agent import RuleAgent
from agent.session import CallSession, DoNotCallError

SESSIONS: dict[str, tuple[CallSession, object]] = {}
LOCK = threading.Lock()
STATIC = os.path.join(ROOT, "static")


def retailers_payload():
    d = get_data()
    plan = {r.retailer_id: r for r in call_plan(d)}
    out = []
    for rid, r in d.retailers.items():
        p = plan[rid]
        out.append({"retailer_id": rid, "name": r.name, "city": r.city, "language": r.language,
                    "speech_lang": SPEECH_CODES.get(r.language, "en-IN"), "distributor_id": r.distributor_id,
                    "segment": r.segment, "outlet_type": r.outlet_type, "do_not_call": r.do_not_call,
                    "call_window": r.call_window, "priority": p.priority, "decision": p.decision,
                    "due_ratio": p.due_ratio, "expected_order_value": p.expected_order_value})
    out.sort(key=lambda x: -x["priority"])
    return {"retailers": out, "llm_available": llm_available(),
            "scenarios": [{k: v for k, v in s.items()} for s in d.scenarios]}


def start_call(body):
    rid, mode = body.get("retailer_id", ""), body.get("mode", "auto")
    try:
        s = CallSession(rid)
    except DoNotCallError as e:
        return {"blocked": True, "message": str(e)}
    warning = None
    agent = make_agent(s, mode)
    try:
        reply = agent.start()
    except Exception as e:  # Claude unavailable -> fall back to the offline engine, keep the demo running
        if isinstance(agent, RuleAgent):
            raise
        warning = f"Claude unavailable ({type(e).__name__}: {str(e)[:120]}); using offline engine."
        s = CallSession(rid)
        s.record.mode = "rule"
        agent = RuleAgent(s)
        reply = agent.start()
    with LOCK:
        SESSIONS[s.session_id] = (s, agent)
    return {"session_id": s.session_id, "reply": reply, "speech": agent.speech, "state": s.state(),
            "engine": s.record.mode, "warning": warning}


def turn(body):
    with LOCK:
        s, agent = SESSIONS[body["session_id"]]
    text = (body.get("text") or "").strip()
    conf = float(body.get("confidence", 1.0) or 1.0)
    reply = agent.turn(text, conf)
    return {"reply": reply, "speech": agent.speech, "state": s.state()}


def end_call(body):
    with LOCK:
        s, _ = SESSIONS.pop(body["session_id"], (None, None))
    if s and not s.ended:
        s.end("NO_ORDER")
    return {"ok": True, "state": s.state() if s else None}


def outputs():
    path = os.path.join(OUT_DIR, "calls.jsonl")
    calls = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f.readlines()[-30:]:
                c = json.loads(line)
                calls.append({k: c[k] for k in ("call_id", "retailer_id", "outcome", "mode", "started_at")} |
                             {"order_value": (c.get("order") or {}).get("order_value")})
    return {"calls": calls[::-1]}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, payload, ctype="application/json"):
        data = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False,
                                                                       default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            with open(os.path.join(STATIC, "index.html"), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if self.path == "/api/retailers":
            return self._send(200, retailers_payload())
        if self.path == "/api/outputs":
            return self._send(200, outputs())
        self._send(404, {"error": "not found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0) or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        routes = {"/api/start": start_call, "/api/turn": turn, "/api/end": end_call}
        fn = routes.get(self.path)
        if not fn:
            return self._send(404, {"error": "not found"})
        try:
            self._send(200, fn(body))
        except KeyError as e:
            self._send(400, {"error": f"unknown {e}"})
        except Exception as e:
            traceback.print_exc()
            self._send(500, {"error": f"{type(e).__name__}: {e}"})

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    get_data()
    print(f"Marico AI telecaller demo on http://localhost:{port}  (Claude available: {llm_available()})")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
