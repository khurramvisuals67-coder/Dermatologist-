"""End-to-end check of AI / human conversation control against a running backend (default http://127.0.0.1:8000).
Creates its own chats and removes them afterwards.   python scripts/control_test.py [base_url]"""
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
import httpx
import psycopg

from app.config import get_settings

B = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
s = get_settings()
http = httpx.Client(base_url=B, timeout=60)
SESS: list[str] = []
FAILS: list[str] = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def login():
    r = http.post("/api/auth/login", json={"username": s.staff_username, "password": s.staff_password})
    return {"Authorization": "Bearer " + r.json()["token"]}


S = login()


def new_chat():
    j = http.post("/api/chat/sessions").json()
    SESS.append(j["session_id"])
    return j["session_id"], {"X-Session-Token": j["token"]}


def say(sid, h, text):
    return http.post("/api/chat/message", json={"session_id": sid, "message": text}, headers=h).json()


def conv(sid):
    return http.get(f"/api/inbox/{sid}", headers=S).json()


def post(path, body=None):
    return http.post(path, json=body or {}, headers=S)


def thread(sid):
    return http.get(f"/api/inbox/{sid}/messages", headers=S).json()


try:
    # 0. global switch starts ON
    http.put("/api/ai", json={"enabled": True}, headers=S)

    # 1. unknown contact -> AI Automatic, AI answers
    sid, h = new_chat()
    r = say(sid, h, "hydrafacial price")
    check("new contact: default mode is AI Automatic", conv(sid)["mode"] == "ai_auto")
    check("AI Automatic: AI answers", r["handled_by"] == "ai" and r["reply"])

    # 2. registered patient (phone from the clinic register) -> Human Only, AI silent, message saved
    ph = psycopg.connect(s.database_url, prepare_threshold=None, autocommit=True).execute(
        "select phone_normalized from patients where patient_type='existing' limit 1").fetchone()[0]
    sid2, h2 = new_chat()
    http.post("/api/chat/identify", json={"session_id": sid2, "phone": ph}, headers=h2)
    r = say(sid2, h2, "hydrafacial price")
    c2 = conv(sid2)
    check("registered patient: default mode is Human Only", c2["mode"] == "human_only" and c2["is_registered"])
    check("Human Only: AI does not answer", r["handled_by"] == "human" and r["reply"] is None)
    check("Human Only: patient message is saved and unread", any(m["content"] == "hydrafacial price" for m in thread(sid2)["messages"]) and c2["unread"] == 1)
    check("Human Only: shows as needing staff", c2["needs_staff"])
    check("Human Only: no AI message was stored", not [m for m in thread(sid2)["messages"] if m["role"] == "assistant"])

    # 3. staff reply reaches the patient
    rr = post(f"/api/inbox/{sid2}/reply", {"text": "Hello, how can we help?"})
    msgs = http.get(f"/api/chat/sessions/{sid2}/messages", headers=h2).json()
    check("staff reply appears in the patient's chat", any(m["role"] == "staff" and m["content"] == "Hello, how can we help?" for m in msgs), str(rr.text))
    check("staff reply: Human Only stays Human Only", conv(sid2)["mode"] == "human_only")

    # 4. AI Paused / Shared / back to AI
    post(f"/api/inbox/{sid2}/mode", {"mode": "ai_paused"})
    r = say(sid2, h2, "lip filler price")
    check("AI Paused: AI does not answer", r["reply"] is None and r["held_reason"] == "ai_paused")
    post(f"/api/inbox/{sid2}/return-to-ai")
    r = say(sid2, h2, "lip filler price")
    check("Return to AI: AI answers again", r["handled_by"] == "ai" and conv(sid2)["mode"] == "ai_auto")

    # 5. Shared: AI answers; once staff replied to that message the AI stays silent
    sid3, h3 = new_chat()
    say(sid3, h3, "hi")
    post(f"/api/inbox/{sid3}/mode", {"mode": "shared"})
    r = say(sid3, h3, "hydrafacial price")
    check("Shared: AI answers", r["handled_by"] == "ai")
    post(f"/api/inbox/{sid3}/reply", {"text": "I'm here too"})
    check("Shared: staff reply keeps Shared mode", conv(sid3)["mode"] == "shared")

    # 6. staff reply while AI Automatic = takeover
    sid4, h4 = new_chat()
    say(sid4, h4, "hi")
    rr = post(f"/api/inbox/{sid4}/reply", {"text": "Hi from the clinic"}).json()
    c4 = conv(sid4)
    check("reply during AI Automatic pauses the AI (takeover)", c4["mode"] == "ai_paused" and rr["mode_changed_to"] == "ai_paused" and c4["assigned_to"])
    r = say(sid4, h4, "hydrafacial price")
    check("after takeover the AI stays silent", r["reply"] is None)

    # 7. timed pause expires
    sid5, h5 = new_chat()
    say(sid5, h5, "hi")
    psycopg.connect(s.database_url, prepare_threshold=None, autocommit=True).execute(
        "update chat_sessions set mode='ai_paused', mode_source='staff', paused_until=now() - interval '1 minute' where id=%s", (sid5,))
    r = say(sid5, h5, "hydrafacial price")
    check("timed pause that has expired: AI answers again", r["handled_by"] == "ai")

    # 8. global switch silences every conversation without changing modes
    http.put("/api/ai", json={"enabled": False}, headers=S)
    r = say(sid, h, "lip filler price")
    check("global OFF: AI silent in an AI Automatic chat", r["reply"] is None and r["held_reason"] == "global_off")
    check("global OFF: conversation mode untouched", conv(sid)["mode"] == "ai_auto")
    http.put("/api/ai", json={"enabled": True}, headers=S)
    r = say(sid, h, "lip filler price")
    check("global ON again: AI answers", r["handled_by"] == "ai")

    # 9. THE RACE (in-process, deterministic): staff take over while Groq is still thinking -> the AI answer must be discarded
    from app.db import conn, init_pool
    from app.services import chat as chat_service, convctl, llm
    init_pool()
    sid6, h6 = new_chat()
    say(sid6, h6, "hi")
    started = threading.Event()
    real_plan = llm.plan_tool

    def slow_groq(message, names):
        started.set()
        time.sleep(2.0)                                   # Groq "thinking"
        return {"tool": "small_talk", "args": {}}, True   # the AI would now answer

    llm.plan_tool = slow_groq
    result = {}
    t = threading.Thread(target=lambda: result.update(r=chat_service.process_message(sid6, "zzqx unmatched wording")))
    t.start()
    started.wait(10)
    with conn() as c:
        convctl.take_over(c, sid6, "Doctor")              # staff take over WHILE the AI call is in flight
    t.join()
    llm.plan_tool = real_plan
    after = thread(sid6)["messages"]
    uq = next(x["seq"] for x in after if x["role"] == "user" and "zzqx" in x["content"])
    check("race: patient message is kept", True)
    check("race: the late AI answer is discarded (not shown to the patient)", result["r"]["reply"] is None and result["r"]["handled_by"] == "human")
    check("race: no AI message was saved after the takeover", not [m for m in after if m["role"] == "assistant" and m["seq"] > uq])
    # and the other direction: no takeover -> the same slow AI answer IS delivered
    sid7, h7 = new_chat()
    say(sid7, h7, "hi")
    llm.plan_tool = slow_groq
    r7 = chat_service.process_message(sid7, "zzqx unmatched wording two")
    llm.plan_tool = real_plan
    check("no takeover: the AI answer through the Groq path is delivered", r7["handled_by"] == "ai" and r7["reply"])
    # global OFF flipped during the Groq call also discards the answer
    sid8, h8 = new_chat()
    say(sid8, h8, "hi")
    started.clear()

    def slow_groq2(message, names):
        started.set(); time.sleep(2.0)
        return {"tool": "small_talk", "args": {}}, True
    llm.plan_tool = slow_groq2
    t = threading.Thread(target=lambda: result.update(r8=chat_service.process_message(sid8, "zzqx unmatched wording three")))
    t.start(); started.wait(10)
    with conn() as c:
        convctl.set_global(c, False, "Doctor")
    t.join()
    llm.plan_tool = real_plan
    http.put("/api/ai", json={"enabled": True}, headers=S)
    check("race: global switch turned OFF during the Groq call discards the answer", result["r8"]["reply"] is None and result["r8"]["held_reason"] == "global_off")

    # 10. assignment + audit trail
    a = post(f"/api/inbox/{sid3}/assign", {"assignee": "Receptionist"}).json()
    check("assign to staff", a["assigned_to"] == "Receptionist")
    check("inbox 'mine/unassigned' filters", any(c["id"] == sid3 for c in http.get("/api/inbox?view=unassigned", headers=S).json()) is False)
    acts = {e["action"] for e in thread(sid4)["events"]}
    check("audit trail records takeover", "takeover" in acts)
    check("inbox requires staff login", http.get("/api/inbox").status_code == 401 and http.post(f"/api/inbox/{sid}/reply", json={"text": "x"}).status_code == 401)
    check("patients cannot read another chat's messages with the wrong token", http.get(f"/api/chat/sessions/{sid4}/messages", headers=h).status_code == 404)
finally:
    http.put("/api/ai", json={"enabled": True}, headers=S)
    with psycopg.connect(s.database_url, prepare_threshold=None, autocommit=True) as c:
        c.execute("delete from chat_sessions where id = any(%s::uuid[])", (SESS,))
    print(f"cleanup: removed {len(SESS)} test chats")
print("\nALL PASSED" if not FAILS else f"\n{len(FAILS)} FAILED: {FAILS}")
sys.exit(1 if FAILS else 0)
