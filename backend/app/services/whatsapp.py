"""WhatsApp Cloud API channel (Meta).

Inbound  : Meta POSTs to /api/whatsapp/webhook -> verify signature -> save once (dedupe by message id) -> the SAME chat engine
           as the website (channel="whatsapp": numbered options, step-by-step booking) -> reply queued in `wa_outbox`.
Outbound : everything the clinic sends (AI reply, staff reply from the Inbox, appointment updates) is written to `wa_outbox`
           in the same transaction as the chat message, then sent. A failed send is retried; permanent errors are kept
           (status 'failed' + reason) so staff can see why a patient did not receive something.
The AI / Human conversation modes apply exactly as on the website: Human Only chats are saved and shown in the Inbox, and
nothing is auto-replied.
"""
import hashlib
import hmac
import logging
import threading
from datetime import datetime, timedelta, timezone

import httpx

from ..config import get_settings
from ..db import conn, fetch_all, fetch_one
from . import convctl
from .clinic import normalize_phone

log = logging.getLogger("clinicflow.whatsapp")
MAX_ATTEMPTS = 5
MAX_BODY = 3900            # WhatsApp text limit is 4096 characters


def configured() -> bool:
    s = get_settings()
    return bool(s.whatsapp_access_token and s.whatsapp_phone_number_id)


# ------------------------------------------------------------------ webhook security
def valid_signature(raw_body: bytes, header: str | None) -> bool:
    """Meta signs every POST with HMAC-SHA256(app secret, raw body) in X-Hub-Signature-256: 'sha256=<hex>'."""
    secret = get_settings().whatsapp_app_secret
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[7:])


# ------------------------------------------------------------------ parsing what Meta sends
def extract_messages(payload: dict) -> list[dict]:
    """Flatten the webhook JSON into [{id, wa_id, name, text, kind}]. Status updates (sent/delivered/read) are ignored."""
    out = []
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            v = change.get("value") or {}
            names = {c.get("wa_id"): (c.get("profile") or {}).get("name") for c in v.get("contacts") or []}
            for m in v.get("messages") or []:
                wa_id = m.get("from")
                kind, text = m.get("type"), None
                if kind == "text":
                    text = ((m.get("text") or {}).get("body") or "").strip()
                elif kind == "interactive":
                    i = m.get("interactive") or {}
                    r = i.get("button_reply") or i.get("list_reply") or {}
                    text = (r.get("title") or "").strip()
                elif kind == "button":
                    text = ((m.get("button") or {}).get("text") or "").strip()
                if m.get("id") and wa_id:
                    out.append({"id": m["id"], "wa_id": wa_id, "name": names.get(wa_id), "text": text, "kind": kind})
    return out


# ------------------------------------------------------------------ conversation <-> phone number
def get_or_create_session(c, wa_id: str, name: str | None) -> dict:
    s = fetch_one(c, "select * from chat_sessions where wa_id=%s", (wa_id,))
    if s:
        return s
    row = c.execute("""insert into chat_sessions (wa_id, contact_phone, contact_name, state) values (%s,%s,%s,'{"channel":"whatsapp"}')
                       on conflict (wa_id) where wa_id is not null do nothing returning *""",
                    (wa_id, normalize_phone(wa_id), (name or None))).fetchone()
    s = row or fetch_one(c, "select * from chat_sessions where wa_id=%s", (wa_id,))
    # Meta has already proven this number belongs to the sender, so a number that matches a patient IS that patient
    # (there is no OTP box on WhatsApp): the chat is linked, marked registered and handled by staff (Human Only default).
    patient = fetch_one(c, "select id, full_name from patients where phone_normalized=%s", (normalize_phone(wa_id),))
    if patient:
        c.execute("update chat_sessions set verified_patient_id=%s, verified_at=now() where id=%s and verified_patient_id is null",
                  (patient["id"], s["id"]))
        convctl.identify(c, s["id"], wa_id, patient["full_name"], registered=True)
    return fetch_one(c, "select * from chat_sessions where id=%s", (s["id"],))


def is_new_message(c, message_id: str, wa_id: str) -> bool:
    return bool(c.execute("insert into wa_inbound (message_id, wa_id) values (%s,%s) on conflict do nothing returning 1",
                          (message_id, wa_id)).fetchone())


# ------------------------------------------------------------------ outbox
def enqueue(c, session_id, wa_id: str, body: str, source: str = "ai") -> None:
    """Queue a message for WhatsApp. Call inside the transaction that saves the chat message; then call kick() after commit."""
    if wa_id and body and body.strip():
        c.execute("insert into wa_outbox (session_id, wa_id, body, source) values (%s,%s,%s,%s)", (session_id, wa_id, body.strip()[:MAX_BODY], source))


def enqueue_for_session(c, session_id, body: str, source: str) -> bool:
    """Queue `body` if this chat lives on WhatsApp (used by staff replies and appointment updates)."""
    r = fetch_one(c, "select wa_id from chat_sessions where id=%s", (session_id,))
    if r and r["wa_id"]:
        enqueue(c, session_id, r["wa_id"], body, source)
        return True
    return False


def kick() -> None:
    """Send what is queued right now without making the caller wait (the scheduler retries anything left over)."""
    if configured():
        threading.Thread(target=flush_outbox, daemon=True).start()


def _graph_url() -> str:
    s = get_settings()
    return f"{s.whatsapp_graph_base.rstrip('/')}/{s.whatsapp_api_version}/{s.whatsapp_phone_number_id}/messages"


def _send(wa_id: str, body: str) -> tuple[str, str | None, str | None]:
    """-> ('sent'|'retry'|'failed', whatsapp message id, error text)."""
    s = get_settings()
    try:
        r = httpx.post(_graph_url(), timeout=15, headers={"Authorization": f"Bearer {s.whatsapp_access_token}"},
                       json={"messaging_product": "whatsapp", "recipient_type": "individual", "to": wa_id,
                             "type": "text", "text": {"preview_url": False, "body": body}})
    except Exception as e:
        return "retry", None, type(e).__name__
    if r.status_code == 200:
        try:
            return "sent", r.json()["messages"][0]["id"], None
        except Exception:
            return "sent", None, None
    try:
        err = r.json().get("error") or {}
    except Exception:
        err = {}
    msg = f"HTTP {r.status_code} code {err.get('code')}: {err.get('message', '')}"[:300]
    if r.status_code == 429 or r.status_code >= 500 or err.get("code") in (4, 80007, 130429):     # rate limited / Meta trouble
        return "retry", None, msg
    return "failed", None, msg                      # e.g. 131047: the 24-hour reply window is closed; 190: bad token


def flush_outbox(limit: int = 10) -> int:
    """Claim due messages (safe with several workers), send them, record the outcome. Returns how many were sent."""
    if not configured():
        return 0
    with conn() as c:
        rows = fetch_all(c, """update wa_outbox set status='sending', claimed_at=now(), attempts=attempts+1 where id in (
                                 select id from wa_outbox
                                 where (status='pending' and next_attempt_at <= now()) or (status='sending' and claimed_at < now() - interval '2 minutes')
                                 order by created_at limit %s for update skip locked) returning id, wa_id, body, attempts""", (limit,))
    sent = 0
    for r in rows:
        status, mid, err = _send(r["wa_id"], r["body"])
        with conn() as c:
            if status == "sent":
                c.execute("update wa_outbox set status='sent', sent_at=now(), wa_message_id=%s, error=null where id=%s", (mid, r["id"]))
                sent += 1
            elif status == "retry" and r["attempts"] < MAX_ATTEMPTS:
                wait = timedelta(seconds=min(300, 5 * 3 ** (r["attempts"] - 1)))
                c.execute("update wa_outbox set status='pending', error=%s, next_attempt_at=%s where id=%s",
                          (err, datetime.now(timezone.utc) + wait, r["id"]))
            else:
                c.execute("update wa_outbox set status='failed', error=%s where id=%s", (err, r["id"]))
                log.warning("WhatsApp message not delivered: %s", err)
    return sent


def handle_batch(messages: list[dict]) -> None:
    """The messages of ONE webhook call, in the order Meta sent them (so a patient's replies are never processed out of order)."""
    for m in messages:
        handle_inbound(m)


# ------------------------------------------------------------------ one inbound message, end to end
def handle_inbound(m: dict) -> None:
    """Runs in the background after Meta got its 200. Never raises (a crash here must not make Meta retry forever)."""
    from . import chat as chat_service
    from . import i18n
    from .. import session_auth as sa
    try:
        with conn() as c:
            if not is_new_message(c, m["id"], m["wa_id"]):
                return                                                   # Meta retried: already handled
            sess = get_or_create_session(c, m["wa_id"], m["name"])
        try:
            sa.rate_limit(f"wa:{m['wa_id']}", get_settings().whatsapp_messages_per_minute, 60)
        except Exception:
            return                                                       # someone flooding: ignore the excess
        if not m["text"]:                                                # photo, voice note, location...
            lang = sess["language"] or "en"
            with conn() as c:
                c.execute("insert into chat_messages (session_id, role, content) values (%s,'user',%s)", (sess["id"], f"[{m['kind']} message]"))
                c.execute("update chat_sessions set last_message_at=now() where id=%s", (sess["id"],))
                if sess["mode"] in ("ai_auto", "shared") and convctl.global_enabled(c):
                    note = i18n.t("wa_unsupported", lang)
                    c.execute("insert into chat_messages (session_id, role, content, intent) values (%s,'assistant',%s,'wa_unsupported')", (sess["id"], note))
                    enqueue(c, sess["id"], m["wa_id"], note, "ai")
            kick()
            return
        out = chat_service.process_message(sess["id"], m["text"], channel="whatsapp", sender_phone=m["wa_id"])
        if out.get("reply"):
            with conn() as c:
                enqueue(c, sess["id"], m["wa_id"], out["text"] or out["reply"], "ai")
        kick()
    except Exception:
        log.exception("WhatsApp inbound handling failed")
