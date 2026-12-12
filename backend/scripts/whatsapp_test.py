"""End-to-end test of the WhatsApp channel WITHOUT Meta: starts its own backend copy (port 8001) wired to a FAKE Graph API
(port 8004), then plays Meta by sending correctly signed webhook calls. Uses the real database and removes everything it creates
(chats for the test numbers, patients with phone prefix 0399, their appointments).      python scripts/whatsapp_test.py"""
import hashlib
import hmac
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
import httpx
import psycopg

from app.config import get_settings

S = get_settings()
BASE, SECRET, VERIFY = "http://127.0.0.1:8001", "test-app-secret", "test-verify-token"
SENT: list[dict] = []          # what the fake WhatsApp received from us
ATTEMPTS: dict[str, int] = {}
FAILS: list[str] = []
NEW_NUM, BOOK_NUM, RETRY_NUM, WINDOW_NUM = "923991230001", "923991230002", "923991230500", "923991230047"
TEST_NUMS = [NEW_NUM, BOOK_NUM, RETRY_NUM, WINDOW_NUM]


class FakeGraph(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))))
        to = body["to"]
        ATTEMPTS[to] = ATTEMPTS.get(to, 0) + 1
        code, out = 200, {"messages": [{"id": "wamid." + uuid.uuid4().hex[:12]}]}
        if self.headers.get("authorization") != "Bearer test-token":
            code, out = 401, {"error": {"code": 190, "message": "bad token"}}
        elif to == RETRY_NUM and ATTEMPTS[to] == 1:
            code, out = 500, {"error": {"code": 1, "message": "temporary"}}
        elif to == WINDOW_NUM:
            code, out = 400, {"error": {"code": 131047, "message": "Re-engagement message: outside the 24 hour window"}}
        if code == 200:
            SENT.append({"to": to, "text": body["text"]["body"]})
        data = json.dumps(out).encode()
        self.send_response(code); self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(data))); self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""), flush=True)
    if not cond:
        FAILS.append(name)


def payload(wa_id, text=None, mid=None, kind="text"):
    msg = {"from": wa_id, "id": mid or "wamid.IN" + uuid.uuid4().hex[:10], "timestamp": str(int(time.time())), "type": kind}
    if kind == "text":
        msg["text"] = {"body": text}
    return {"object": "whatsapp_business_account", "entry": [{"id": "1", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp", "metadata": {"phone_number_id": "555"}, "contacts": [{"wa_id": wa_id, "profile": {"name": "Test Person"}}],
        "messages": [msg]}}]}]}


def post(http, body, secret=SECRET, sign=True):
    raw = json.dumps(body).encode()
    h = {"content-type": "application/json"}
    if sign:
        h["x-hub-signature-256"] = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return http.post("/api/whatsapp/webhook", content=raw, headers=h)


def wait_for(pred, seconds=25):
    end = time.time() + seconds
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.3)
    return False


def sent_to(num):
    return [m for m in SENT if m["to"] == num]


def main():
    env = dict(os.environ, WHATSAPP_VERIFY_TOKEN=VERIFY, WHATSAPP_APP_SECRET=SECRET, WHATSAPP_ACCESS_TOKEN="test-token",
               WHATSAPP_PHONE_NUMBER_ID="555", WHATSAPP_GRAPH_BASE="http://127.0.0.1:8004", SCHEDULER_ENABLED="true",
               RATE_LIMIT_IP_PER_MINUTE="100000", PYTHONIOENCODING="utf-8")
    graph = ThreadingHTTPServer(("127.0.0.1", 8004), FakeGraph)
    threading.Thread(target=graph.serve_forever, daemon=True).start()
    log = open(ROOT.parent / "logs" / "whatsapp_test.log", "a", encoding="utf-8")
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8001"], env=env, stdout=log, stderr=log)
    db = psycopg.connect(S.database_url, prepare_threshold=None, autocommit=True)
    try:
        http = httpx.Client(base_url=BASE, timeout=60)
        for _ in range(90):
            try:
                if http.get("/api/health").status_code == 200:
                    break
            except Exception:
                time.sleep(1)
        tok = http.post("/api/auth/login", json={"username": S.staff_username, "password": S.staff_password}).json()["token"]
        staff = {"Authorization": "Bearer " + tok}

        # --- webhook security
        r = http.get("/api/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "12345"})
        check("setup: Meta's verification gets the challenge back", r.status_code == 200 and r.text == "12345")
        check("setup: wrong verify token is refused", http.get("/api/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "1"}).status_code == 403)
        check("security: unsigned message is refused", post(http, payload(NEW_NUM, "hi"), sign=False).status_code == 403)
        check("security: wrongly signed message is refused", post(http, payload(NEW_NUM, "hi"), secret="wrong").status_code == 403)
        check("nothing was answered for the refused calls", not sent_to(NEW_NUM))

        # --- an unknown number: the AI answers on WhatsApp
        mid = "wamid.DUP" + uuid.uuid4().hex[:6]
        check("webhook answers 200 straight away", post(http, payload(NEW_NUM, "hi", mid)).status_code == 200)
        check("unknown number gets an AI reply on WhatsApp", wait_for(lambda: sent_to(NEW_NUM)), str(SENT))
        first = sent_to(NEW_NUM)[0]["text"] if sent_to(NEW_NUM) else ""
        check("reply is plain text with numbered options", "1." in first and "Reply with a number" in first, first[:120])
        n = len(sent_to(NEW_NUM))
        post(http, payload(NEW_NUM, "hi", mid)); time.sleep(4)
        check("Meta retrying the same message does not get a second answer", len(sent_to(NEW_NUM)) == n)
        post(http, payload(NEW_NUM, "1")); wait_for(lambda: len(sent_to(NEW_NUM)) > n)
        check("replying with a number works (menu)", len(sent_to(NEW_NUM)) > n and "Laser" in sent_to(NEW_NUM)[-1]["text"], str(sent_to(NEW_NUM)[-1:] ))
        n = len(sent_to(NEW_NUM))
        post(http, payload(NEW_NUM, kind="image")); wait_for(lambda: len(sent_to(NEW_NUM)) > n)
        check("a photo/voice note gets the 'text only' notice", len(sent_to(NEW_NUM)) > n)
        row = db.execute("select mode, is_registered, wa_id from chat_sessions where wa_id=%s", (NEW_NUM,)).fetchone()
        check("one chat per number, AI Automatic for an unknown contact", row and row[0] == "ai_auto" and not row[1])

        # --- a registered patient: Human Only, no auto-reply, staff reply goes out on WhatsApp
        ph = db.execute("select phone_normalized from patients where phone_normalized not like '0399%' and phone_normalized like '03%' limit 1").fetchone()[0]
        reg = "92" + ph[1:]
        TEST_NUMS.append(reg)
        post(http, payload(reg, "hello i want to ask about my treatment")); time.sleep(5)
        row = db.execute("select id, mode, is_registered, verified_patient_id is not null from chat_sessions where wa_id=%s", (reg,)).fetchone()
        check("registered patient: chat created, Human Only, linked to the patient record", row and row[1] == "human_only" and row[2] and row[3], str(row))
        check("registered patient: the AI did NOT answer", not sent_to(reg))
        inbox = http.get("/api/inbox", headers=staff).json()
        mine = [c for c in inbox if c["id"] == str(row[0])]
        check("registered patient: message waits in the Inbox, marked WhatsApp and needs reply", mine and mine[0]["is_whatsapp"] and mine[0]["needs_staff"] and mine[0]["unread"] == 1, str(mine[:1]))
        r = http.post(f"/api/inbox/{row[0]}/reply", json={"text": "Hello, the doctor will see you at 11."}, headers=staff)
        check("staff reply from the Inbox is delivered to the patient's WhatsApp", r.status_code == 201 and wait_for(lambda: sent_to(reg)) and sent_to(reg)[-1]["text"] == "Hello, the doctor will see you at 11.", str(SENT[-2:]))

        # --- booking by text on WhatsApp (the number is already known, so the phone is not asked again)
        for t in ("I want to book an appointment", "Test Booker"):
            post(http, payload(BOOK_NUM, t)); time.sleep(0.5)
            wait_for(lambda: sent_to(BOOK_NUM) and len(sent_to(BOOK_NUM)) >= (1 if t.startswith("I want") else 2))
        texts = [m["text"] for m in sent_to(BOOK_NUM)]
        check("booking: asks the name, then goes straight to the day (number already known)", len(texts) >= 2 and "full name" in texts[0] and "Which day" in texts[1], str(texts))
        post(http, payload(BOOK_NUM, "1")); wait_for(lambda: len(sent_to(BOOK_NUM)) >= 3)
        post(http, payload(BOOK_NUM, "2")); wait_for(lambda: len(sent_to(BOOK_NUM)) >= 4)
        last = sent_to(BOOK_NUM)[-1]["text"] if len(sent_to(BOOK_NUM)) >= 4 else ""
        check("booking: confirmed on WhatsApp with a reference", "is booked for" in last and "Reference" in last, last[:150])
        check("booking: appointment saved for that number", db.execute("select count(*) from appointments a join patients p on p.id=a.patient_id where p.phone_normalized='03991230002'").fetchone()[0] == 1)

        # --- delivery problems
        post(http, payload(RETRY_NUM, "hi"))
        check("temporary Meta error (500): the message is retried and arrives", wait_for(lambda: sent_to(RETRY_NUM), 45) and ATTEMPTS[RETRY_NUM] >= 2, str(ATTEMPTS))
        post(http, payload(WINDOW_NUM, "hi")); time.sleep(6)
        failed = db.execute("select status, error from wa_outbox where wa_id=%s", (WINDOW_NUM,)).fetchall()
        check("closed 24-hour window: marked failed with the reason (not retried forever)", failed and failed[0][0] == "failed" and "131047" in (failed[0][1] or ""), str(failed))
        sid = db.execute("select id from chat_sessions where wa_id=%s", (WINDOW_NUM,)).fetchone()[0]
        th = http.get(f"/api/inbox/{sid}/messages", headers=staff).json()
        check("Inbox shows the failed delivery to staff", th["failed_deliveries"] and "131047" in th["failed_deliveries"][0]["error"])
        check("the Inbox needs a staff login", http.get("/api/inbox").status_code == 401)

        # --- website chat is unaffected
        s = http.post("/api/chat/sessions").json()
        r = http.post("/api/chat/message", json={"session_id": s["session_id"], "message": "hydrafacial price"}, headers={"X-Session-Token": s["token"]}).json()
        check("website chat still works", r["handled_by"] == "ai" and r["reply"])
        db.execute("delete from chat_sessions where id=%s", (s["session_id"],))
    finally:
        srv.terminate()
        subprocess.run(["taskkill", "/PID", str(srv.pid), "/T", "/F"], capture_output=True)
        ids = [r[0] for r in db.execute("select id from patients where phone_normalized like '0399%'").fetchall()]
        if ids:
            for t in ("notifications", "appointments"):
                db.execute(f"delete from {t} where patient_id = any(%s)", (ids,))
        db.execute("delete from chat_sessions where wa_id = any(%s)", (TEST_NUMS,))
        db.execute("delete from wa_inbound where wa_id = any(%s)", (TEST_NUMS,))
        db.execute("delete from wa_outbox where wa_id = any(%s)", (TEST_NUMS,))
        if ids:
            db.execute("delete from patients where id = any(%s)", (ids,))
        print(f"cleanup done; real patients in database: {db.execute('select count(*) from patients').fetchone()[0]}")
    print("\nALL PASSED" if not FAILS else f"\n{len(FAILS)} FAILED: {FAILS}")
    sys.exit(1 if FAILS else 0)


main()
