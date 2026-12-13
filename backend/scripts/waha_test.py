"""End-to-end test of the WAHA (self-hosted WhatsApp gateway) channel WITHOUT a real WAHA: starts its own backend copy (port 8001)
wired to a FAKE WAHA (port 8005), then plays WAHA by sending signed webhook events. Uses the real database and removes everything
it creates (chats for the test chat ids, patients with phone prefix 0399, their appointments).      python scripts/waha_test.py"""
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
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
import httpx
import psycopg

from app.config import get_settings

S = get_settings()
BASE, SECRET, KEY = "http://127.0.0.1:8001", "test-hook-secret", "test-waha-key"
SENT: list[dict] = []
CALLS: list[tuple] = []        # (path, chatId, time) for sendSeen / startTyping / stopTyping / sendText
ATTEMPTS: dict[str, int] = {}
FAILS: list[str] = []
NEW, BOOK, RETRY = "923991240001@c.us", "923991240002@c.us", "923991240500@c.us"
LID_KNOWN, LID_PHONE, LID_UNKNOWN = "77001122334455@lid", "923991240003", "77009999999999@lid"
STALE, OLD, CHATTY, WARNED, FLOOD, MEDIA = (f"9239912406{i:02d}@c.us" for i in range(1, 7))
CAP = {"v": "NONE"}
TEST_IDS = [NEW, BOOK, RETRY, LID_KNOWN, LID_UNKNOWN, LID_PHONE + "@c.us", "77005555555555@lid", STALE, OLD, CHATTY, WARNED, FLOOD, MEDIA]


class FakeWaha(BaseHTTPRequestHandler):
    def _out(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code); self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(data))); self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get("x-api-key") != KEY:
            return self._out(401, {"message": "Unauthorized"})
        if self.path == "/api/sessions/default":
            return self._out(200, {"name": "default", "status": "WORKING", "me": {"id": "923330000000@c.us", "pushName": "Clinic",
                                   "reachoutTimelock": None, "messageCapping": {"cappingStatus": CAP["v"], "totalQuota": -1, "usedQuota": 0}}})
        if self.path.startswith("/api/default/lids/"):
            lid = unquote(self.path.rsplit("/", 1)[1])
            return self._out(200, {"lid": lid, "pn": (LID_PHONE + "@c.us") if lid == LID_KNOWN else None})
        self._out(404, {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))))
        if self.headers.get("x-api-key") != KEY:
            return self._out(401, {"message": "Unauthorized"})
        CALLS.append((self.path, body.get("chatId"), time.time()))
        if self.path in ("/api/sendSeen", "/api/startTyping", "/api/stopTyping"):
            return self._out(201, {})
        if self.path != "/api/sendText":
            return self._out(404, {})
        to = body["chatId"]
        ATTEMPTS[to] = ATTEMPTS.get(to, 0) + 1
        if to == RETRY and ATTEMPTS[to] == 1:
            return self._out(422, {"message": "Session status is not as expected (STARTING)"})
        SENT.append({"to": to, "text": body["text"], "session": body["session"]})
        self._out(201, {"id": "true_" + to + "_" + uuid.uuid4().hex[:10].upper()})

    def log_message(self, *a):
        pass


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""), flush=True)
    if not cond:
        FAILS.append(name)


def event(chat_id, text=None, mid=None, from_me=False, media=False, data=None, kind="message", session="default", age=0):
    return {"id": "evt_" + uuid.uuid4().hex, "timestamp": int(time.time() * 1000), "event": kind, "session": session,
            "me": {"id": "923330000000@c.us", "pushName": "Clinic"}, "engine": "GOWS",
            "payload": {"id": mid or f"false_{chat_id}_{uuid.uuid4().hex[:12].upper()}", "timestamp": int(time.time()) - age, "from": chat_id,
                        "fromMe": from_me, "source": "app", "to": "923330000000@c.us", "body": text or "", "hasMedia": media,
                        "ack": 1, "_data": data or {"Info": {"PushName": "Test Person"}}}}


def post(http, body, secret=SECRET, sign=True, token=None):
    raw = json.dumps(body).encode()
    h = {"content-type": "application/json"}
    if sign:
        h["x-webhook-hmac"] = hmac.new(secret.encode(), raw, hashlib.sha512).hexdigest()
        h["x-webhook-hmac-algorithm"] = "sha512"
    return http.post("/api/whatsapp/waha", content=raw, headers=h, params={"token": token} if token else None)


def wait_for(pred, seconds=25):
    end = time.time() + seconds
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.3)
    return False


def sent_to(cid):
    return [m for m in SENT if m["to"] == cid]


def main():
    env = dict(os.environ, WAHA_URL="http://127.0.0.1:8005", WAHA_API_KEY=KEY, WAHA_WEBHOOK_SECRET=SECRET, WHATSAPP_PROVIDER="auto",
               WHATSAPP_ACCESS_TOKEN="", WHATSAPP_PHONE_NUMBER_ID="", SCHEDULER_ENABLED="true",
               RATE_LIMIT_IP_PER_MINUTE="100000", PYTHONIOENCODING="utf-8",
               WAHA_TYPING_MIN_SECONDS="1", WAHA_TYPING_MAX_SECONDS="2.5", WAHA_GAP_MIN_SECONDS="1", WAHA_GAP_MAX_SECONDS="2", WAHA_HEALTH_CACHE_SECONDS="1")
    fake = ThreadingHTTPServer(("127.0.0.1", 8005), FakeWaha)
    threading.Thread(target=fake.serve_forever, daemon=True).start()
    log = open(ROOT.parent / "logs" / "waha_test.log", "a", encoding="utf-8")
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

        # --- security
        check("security: unsigned event is refused", post(http, event(NEW, "hi"), sign=False).status_code == 403)
        check("security: wrongly signed event is refused", post(http, event(NEW, "hi"), secret="wrong").status_code == 403)
        check("security: wrong ?token= is refused", post(http, event(NEW, "hi"), sign=False, token="nope").status_code == 403)
        check("session.status event is accepted", post(http, {"event": "session.status", "session": "default", "payload": {"status": "WORKING"}}).status_code == 200)
        time.sleep(2)
        check("nothing was answered so far", not SENT, str(SENT))

        # --- ignored messages
        post(http, event(NEW, "note to self", from_me=True))
        post(http, event("120363000000000000@g.us", "hello group"))
        post(http, event("status@broadcast", "story"))
        post(http, event(NEW, "other session", session="other"))
        time.sleep(3)
        check("own messages, groups, status and other sessions are ignored", not SENT, str(SENT))

        # --- an unknown number (HMAC signed): the AI answers through WAHA sendText
        mid = f"false_{NEW}_DUP{uuid.uuid4().hex[:6]}"
        check("webhook answers 200 straight away", post(http, event(NEW, "hi", mid)).status_code == 200)
        check("unknown number gets an AI reply via WAHA", wait_for(lambda: sent_to(NEW)), str(SENT))
        first = sent_to(NEW)[0] if sent_to(NEW) else {}
        check("reply uses the configured session and numbered options", first.get("session") == "default" and "1." in first.get("text", ""), str(first)[:150])
        seq = [c for c in CALLS if c[1] == NEW]
        paths = [c[0] for c in seq]
        ok = "/api/sendText" in paths and paths.index("/api/sendSeen") < paths.index("/api/startTyping") < paths.index("/api/stopTyping") < paths.index("/api/sendText")
        check("anti-block: seen -> typing -> stop typing -> send, in that order", ok, str(paths[:6]))
        t_start = next(c[2] for c in seq if c[0] == "/api/startTyping")
        t_send = next(c[2] for c in seq if c[0] == "/api/sendText")
        check("anti-block: 'typing...' is shown for at least 1 s before the reply", t_send - t_start >= 0.95, f"{t_send - t_start:.2f}s")
        n = len(sent_to(NEW))
        post(http, event(NEW, "hi", mid)); time.sleep(4)
        check("WAHA re-sending the same message does not get a second answer", len(sent_to(NEW)) == n)
        post(http, event(NEW, "1"), sign=False, token=SECRET); wait_for(lambda: len(sent_to(NEW)) > n)
        check("?token= auth works and numbered reply works (menu)", len(sent_to(NEW)) > n and "Laser" in sent_to(NEW)[-1]["text"], str(sent_to(NEW)[-1:]))
        n = len(sent_to(NEW))
        post(http, event(NEW, media=True)); wait_for(lambda: len(sent_to(NEW)) > n)
        check("a photo/voice note gets the 'text only' notice", len(sent_to(NEW)) > n)
        row = db.execute("select mode, is_registered, contact_phone from chat_sessions where wa_id=%s", (NEW,)).fetchone()
        check("chat stored with the phone number, AI Automatic", row and row[0] == "ai_auto" and not row[1] and row[2] == "03991240001", str(row))

        # --- hidden numbers (@lid)
        post(http, event(LID_KNOWN, "hi")); wait_for(lambda: sent_to(LID_KNOWN))
        row = db.execute("select contact_phone from chat_sessions where wa_id=%s", (LID_KNOWN,)).fetchone()
        check("@lid with a known number: reply goes back to the same @lid, number stored", sent_to(LID_KNOWN) and row and row[0] == "03991240003", str(row))
        n = len(sent_to(LID_PHONE + "@c.us"))
        post(http, event(LID_PHONE + "@c.us", "1")); wait_for(lambda: len(sent_to(LID_PHONE + "@c.us")) > n)
        cnt = db.execute("select count(*) from chat_sessions where contact_phone='03991240003'").fetchone()[0]
        check("same person as @lid and @c.us stays ONE chat (reply to the id used now)", cnt == 1 and len(sent_to(LID_PHONE + "@c.us")) > n, f"chats={cnt}")
        data = {"Info": {"PushName": "Alt Person", "SenderAlt": "923991240001:7@s.whatsapp.net"}}
        post(http, event("77005555555555@lid", "hello again", data=data)); wait_for(lambda: sent_to("77005555555555@lid"))
        check("@lid with SenderAlt in _data: joins the existing chat for that number",
              db.execute("select count(*) from chat_sessions where contact_phone='03991240001'").fetchone()[0] == 1 and sent_to("77005555555555@lid"), str(SENT[-1:]))
        post(http, event(LID_UNKNOWN, "hi")); wait_for(lambda: sent_to(LID_UNKNOWN))
        row = db.execute("select contact_phone from chat_sessions where wa_id=%s", (LID_UNKNOWN,)).fetchone()
        check("@lid with no known number: replies to the @lid, no phone stored", sent_to(LID_UNKNOWN) and row and row[0] is None, str(row))

        # --- a registered patient: Human Only, no auto-reply, staff reply goes out via WAHA
        ph = db.execute("select phone_normalized from patients where phone_normalized not like '0399%' and phone_normalized like '03%' limit 1").fetchone()[0]
        reg = "92" + ph[1:] + "@c.us"
        TEST_IDS.append(reg)
        post(http, event(reg, "hello i want to ask about my treatment")); time.sleep(5)
        row = db.execute("select id, mode, is_registered, verified_patient_id is not null from chat_sessions where wa_id=%s", (reg,)).fetchone()
        check("registered patient: Human Only and linked to the patient record", row and row[1] == "human_only" and row[2] and row[3], str(row))
        check("registered patient: the AI did NOT answer", not sent_to(reg))
        r = http.post(f"/api/inbox/{row[0]}/reply", json={"text": "Hello, the doctor will see you at 11."}, headers=staff)
        check("staff reply from the Inbox is delivered through WAHA", r.status_code == 201 and wait_for(lambda: sent_to(reg)) and sent_to(reg)[-1]["text"] == "Hello, the doctor will see you at 11.", str(SENT[-2:]))

        # --- booking by text
        post(http, event(BOOK, "I want to book an appointment")); wait_for(lambda: len(sent_to(BOOK)) >= 1)
        post(http, event(BOOK, "Test Booker")); wait_for(lambda: len(sent_to(BOOK)) >= 2)
        post(http, event(BOOK, "1")); wait_for(lambda: len(sent_to(BOOK)) >= 3)
        post(http, event(BOOK, "2")); wait_for(lambda: len(sent_to(BOOK)) >= 4)
        last = sent_to(BOOK)[-1]["text"] if len(sent_to(BOOK)) >= 4 else ""
        check("booking by text is confirmed with a reference", "is booked for" in last and "Reference" in last, str([m["text"][:60] for m in sent_to(BOOK)]))
        times = [c[2] for c in CALLS if c[1] == BOOK and c[0] == "/api/sendText"]
        check("anti-block: one send at a time per chat, never two in the same second", all(b - a >= 0.9 for a, b in zip(times, times[1:])), str([round(b - a, 2) for a, b in zip(times, times[1:])]))
        check("booking saved for that number", db.execute("select count(*) from appointments a join patients p on p.id=a.patient_id where p.phone_normalized='03991240002'").fetchone()[0] == 1)

        # --- WAHA not ready (422) -> retried
        post(http, event(RETRY, "hi"))
        check("WAHA session not ready (422): retried and delivered", wait_for(lambda: sent_to(RETRY), 45) and ATTEMPTS[RETRY] >= 2,
              str(db.execute("select status, attempts, error, next_attempt_at, now() from wa_outbox where wa_id=%s", (RETRY,)).fetchall()))

        # ===== number-safety rules =====
        r = http.get("/api/whatsapp/link").json()
        check("public wa.me link uses the connected number", r.get("available") and r.get("link") == "https://wa.me/923330000000?text=Hi", str(r))
        check("status needs a staff login", http.get("/api/whatsapp/status").status_code == 401)
        st = http.get("/api/whatsapp/status", headers=staff).json()
        check("status: connected, no limits", st.get("level") == "ok" and st.get("status") == "WORKING", str(st))

        post(http, event(STALE, "hi", age=3600)); time.sleep(5)
        cnt = db.execute("select count(*) from chat_messages m join chat_sessions s on s.id=m.session_id where s.wa_id=%s and m.role='user'", (STALE,)).fetchone()[0]
        check("1-hour-old message (backlog): saved for staff, NO auto-reply", not sent_to(STALE) and cnt == 1, f"sent={sent_to(STALE)} saved={cnt}")

        def chat_with_reply(cid):
            post(http, event(cid, "hi")); wait_for(lambda: sent_to(cid))
            return db.execute("select id from chat_sessions where wa_id=%s", (cid,)).fetchone()[0]

        def staff_says(sid, text):
            return http.post(f"/api/inbox/{sid}/reply", json={"text": text}, headers=staff).status_code

        def outbox_status(cid, text):
            row = db.execute("select status, error from wa_outbox where wa_id=%s and body=%s order by created_at desc limit 1", (cid, text)).fetchone()
            return row or (None, None)

        sid = chat_with_reply(OLD)
        db.execute("update chat_messages set created_at = now() - interval '8 days' where session_id=%s and role='user'", (sid,))
        staff_says(sid, "Reminder about your visit")
        wait_for(lambda: outbox_status(OLD, "Reminder about your visit")[0] == "failed", 20)
        st_, err = outbox_status(OLD, "Reminder about your visit")
        check("staff message to a patient silent for 8 days is held back (with the reason)", st_ == "failed" and "last wrote 8 day" in (err or "") and len(sent_to(OLD)) == 1, f"{st_} {err}")
        th = http.get(f"/api/inbox/{sid}/messages", headers=staff).json()
        check("Inbox shows why it was not sent", th["failed_deliveries"] and "last wrote" in th["failed_deliveries"][0]["error"])

        sid = chat_with_reply(CHATTY)
        for k in range(3):
            staff_says(sid, f"Message {k + 1}")
            wait_for(lambda k=k: len(sent_to(CHATTY)) >= k + 2, 20)
        staff_says(sid, "Message 4")
        wait_for(lambda: outbox_status(CHATTY, "Message 4")[0] == "failed", 20)
        st_, err = outbox_status(CHATTY, "Message 4")
        check("max 4 messages in a row without an answer: the 5th is held back", len(sent_to(CHATTY)) == 4 and st_ == "failed" and "already 4" in (err or ""), f"sent={len(sent_to(CHATTY))} {st_} {err}")
        post(http, event(CHATTY, "ok thanks")); time.sleep(1)
        staff_says(sid, "Message 5")
        check("after the patient answers, staff can write again", wait_for(lambda: outbox_status(CHATTY, "Message 5")[0] == "sent", 20))

        sid = chat_with_reply(WARNED)
        db.execute("update chat_messages set created_at = now() - interval '2 days' where session_id=%s and role='user'", (sid,))
        CAP["v"] = "FIRST_WARNING"; time.sleep(2)
        st = http.get("/api/whatsapp/status?refresh=true", headers=staff).json()
        check("WhatsApp warning is detected and shown", st.get("level") == "caution" and "FIRST" in (st.get("capping") or ""), str(st))
        staff_says(sid, "Follow-up after 2 days")
        wait_for(lambda: outbox_status(WARNED, "Follow-up after 2 days")[0] == "failed", 20)
        st_, err = outbox_status(WARNED, "Follow-up after 2 days")
        check("under a warning, staff messages only reach people who wrote in the last 24 h", st_ == "failed" and "limit 1" in (err or ""), f"{st_} {err}")
        CAP["v"] = "NONE"; time.sleep(2)

        for k in range(16):
            post(http, event(FLOOD, "hi"))
        wait_for(lambda: (db.execute("select mode from chat_sessions where wa_id=%s", (FLOOD,)).fetchone() or [""])[0] == "human_only", 60)
        time.sleep(3)
        mode = db.execute("select mode from chat_sessions where wa_id=%s", (FLOOD,)).fetchone()[0]
        check("flood/bot (16 messages in a burst): AI stops for that chat, staff decide", mode == "human_only" and len(sent_to(FLOOD)) < 16, f"mode={mode} replies={len(sent_to(FLOOD))}")

        post(http, event(MEDIA, media=True)); wait_for(lambda: sent_to(MEDIA))
        post(http, event(MEDIA, media=True)); post(http, event(MEDIA, media=True)); time.sleep(6)
        check("3 photos in a row get ONE 'please type' notice, not three", len(sent_to(MEDIA)) == 1, str(len(sent_to(MEDIA))))

        sid_m = db.execute("select id from chat_sessions where wa_id=%s", (MEDIA,)).fetchone()[0]
        db.execute("insert into wa_outbox (session_id, wa_id, body, source, status, route) values (%s,%s,'FOREIGN','staff','queued','waha:someone-else')", (sid_m, MEDIA))
        time.sleep(15)
        left = db.execute("select status from wa_outbox where wa_id=%s and body='FOREIGN'", (MEDIA,)).fetchall()
        check("messages queued by ANOTHER backend/number are never sent by this one", not [m for m in SENT if m["text"] == "FOREIGN"] and left == [("queued",)], str(left))

        s = http.post("/api/chat/sessions").json()
        r = http.post("/api/chat/message", json={"session_id": s["session_id"], "message": "hydrafacial price"}, headers={"X-Session-Token": s["token"]}).json()
        check("website chat still works", r["reply"])
        db.execute("delete from chat_sessions where id=%s", (s["session_id"],))
    finally:
        srv.terminate()
        subprocess.run(["taskkill", "/PID", str(srv.pid), "/T", "/F"], capture_output=True)
        ids = [r[0] for r in db.execute("select id from patients where phone_normalized like '0399%'").fetchall()]
        if ids:
            for t in ("notifications", "appointments"):
                db.execute(f"delete from {t} where patient_id = any(%s)", (ids,))
        db.execute("delete from chat_sessions where wa_id = any(%s) or wa_id like '7700%%'", (TEST_IDS,))
        db.execute("delete from wa_inbound where wa_id = any(%s) or wa_id like '7700%%' or wa_id like '9239912%%'", (TEST_IDS,))
        db.execute("delete from wa_outbox where wa_id = any(%s) or wa_id like '7700%%'", (TEST_IDS,))
        if ids:
            db.execute("delete from patients where id = any(%s)", (ids,))
        print(f"cleanup done; real patients in database: {db.execute('select count(*) from patients').fetchone()[0]}")
    print("\nALL PASSED" if not FAILS else f"\n{len(FAILS)} FAILED: {FAILS}")
    sys.exit(1 if FAILS else 0)


main()
