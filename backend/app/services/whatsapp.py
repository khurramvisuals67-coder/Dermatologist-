"""WhatsApp channel: Meta Cloud API, or a self-hosted WAHA gateway (WAHA_URL set; see WHATSAPP.md).

Inbound  : Meta POSTs to /api/whatsapp/webhook -> verify signature -> save once (dedupe by message id) -> the SAME chat engine
           as the website (channel="whatsapp": numbered options, step-by-step booking) -> reply queued in `wa_outbox`.
Outbound : everything the clinic sends (AI reply, staff reply from the Inbox, appointment updates) is written to `wa_outbox`
           in the same transaction as the chat message, then sent. A failed send is retried; permanent errors are kept
           (status 'failed' + reason) so staff can see why a patient did not receive something.
The AI / Human conversation modes apply exactly as on the website: Human Only chats are saved and shown in the Inbox, and
nothing is auto-replied.
With WAHA, `wa_id` is WAHA's chat id ("923001234567@c.us", or "<id>@lid" when WhatsApp hides the number).
"""
import hashlib
import hmac
import logging
import random
import re
import threading
import time
from urllib.parse import quote
from datetime import datetime, timedelta, timezone

import httpx

from ..config import get_settings
from ..db import conn, fetch_all, fetch_one
from . import convctl
from .clinic import normalize_phone

log = logging.getLogger("clinicflow.whatsapp")
MAX_ATTEMPTS = 5
MAX_BODY = 3900            # WhatsApp text limit is 4096 characters


def provider() -> str:
    s = get_settings()
    p = (s.whatsapp_provider or "auto").lower()
    if p in ("meta", "waha"):
        return p
    return "waha" if s.waha_url else "meta"


def configured() -> bool:
    s = get_settings()
    if provider() == "waha":
        return bool(s.waha_url)
    return bool(s.whatsapp_access_token and s.whatsapp_phone_number_id)


def route() -> str:
    """Which sender this backend is: messages are only ever sent by the backend whose route they were queued for."""
    s = get_settings()
    if provider() == "waha":
        key = f"{_waha_base().lower()}|{s.waha_session}"
        return "waha:" + hashlib.sha256(key.encode()).hexdigest()[:16]
    return "meta:" + hashlib.sha256(f"{s.whatsapp_graph_base}|{s.whatsapp_phone_number_id}".encode()).hexdigest()[:16]


def phone_of(wa_id: str | None) -> str | None:
    """Digits of the phone number behind a chat id, if visible ('923001234567@c.us' -> '923001234567'; '@lid' -> None)."""
    if not wa_id:
        return None
    if "@" not in wa_id:
        return wa_id if wa_id.isdigit() else None
    user, server = wa_id.split("@", 1)
    return user if server in ("c.us", "s.whatsapp.net") and user.isdigit() else None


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


# ------------------------------------------------------------------ WAHA (self-hosted gateway)
def waha_valid(raw_body: bytes, hmac_header: str | None, token: str | None) -> bool:
    """WAHA signs the body with HMAC-SHA512 (X-Webhook-Hmac) when WHATSAPP_HOOK_HMAC_KEY is set; a ?token= in the hook URL
    is accepted as well. Without WAHA_WEBHOOK_SECRET nothing is accepted."""
    secret = get_settings().waha_webhook_secret
    if not secret:
        return False
    if hmac_header:
        expected = hmac.new(secret.encode(), raw_body, hashlib.sha512).hexdigest()
        if hmac.compare_digest(expected, hmac_header.strip().lower()):
            return True
    return bool(token) and hmac.compare_digest(token, secret)


_ALT_KEYS = {"senderalt", "remotejidalt", "participantalt", "sender_pn", "senderpn"}


def _jid_phone(v) -> str | None:
    """'923001234567@s.whatsapp.net' / '923001234567:12@s.whatsapp.net' / '923001234567@c.us' -> '923001234567'."""
    if not isinstance(v, str) or v.count("@") != 1:
        return None
    user, server = v.split("@")
    user = user.split(":")[0]
    return user if server in ("s.whatsapp.net", "c.us") and user.isdigit() and 8 <= len(user) <= 15 else None


def _find_phone_jid(obj, depth: int = 0) -> str | None:
    """Look inside WAHA's engine-specific `_data` for the SENDER's phone jid (keys like SenderAlt / remoteJidAlt only:
    a generic search could pick up the clinic's own number)."""
    if depth > 4 or not isinstance(obj, (dict, list)):
        return None
    items = obj.items() if isinstance(obj, dict) else ((None, v) for v in obj)
    for k, v in items:
        if isinstance(k, str) and k.lower() in _ALT_KEYS and _jid_phone(v):
            return _jid_phone(v)
        found = _find_phone_jid(v, depth + 1)
        if found:
            return found
    return None


def _waha_base() -> str:
    """WAHA_URL as typed in Railway, made safe: quotes/spaces/trailing '/' removed, https:// added if missing."""
    u = (get_settings().waha_url or "").strip().strip('"').strip("'").strip().rstrip("/")
    if u and "://" not in u:
        u = "https://" + u
    return u


def _waha_headers() -> dict:
    key = get_settings().waha_api_key
    return {"X-Api-Key": key} if key else {}


def _lid_to_phone(lid: str) -> str | None:
    s = get_settings()
    try:
        r = httpx.get(f"{_waha_base()}/api/{s.waha_session}/lids/{quote(lid, safe='')}", headers=_waha_headers(), timeout=8)
        if r.status_code == 200:
            return phone_of((r.json() or {}).get("pn"))
    except Exception:
        pass
    return None


def waha_extract(event: dict) -> list[dict]:
    """A WAHA 'message' event -> [{id, wa_id, name, text, kind, phone}]. Our own messages, groups, status and channels are ignored."""
    if event.get("event") != "message" or (event.get("session") or "default") != get_settings().waha_session:
        return []
    p = event.get("payload") or {}
    chat_id, mid = p.get("from") or "", p.get("id")
    if not mid or not chat_id or p.get("fromMe") or not chat_id.endswith(("@c.us", "@lid", "@s.whatsapp.net")):
        return []
    data = p.get("_data") or {}
    info = data.get("Info") if isinstance(data.get("Info"), dict) else {}
    name = data.get("notifyName") or data.get("pushName") or info.get("PushName") or None
    text = (p.get("body") or "").strip()
    kind = "text" if text else ("media" if p.get("hasMedia") else (p.get("type") or data.get("type") or "unsupported"))
    phone = phone_of(chat_id) or _find_phone_jid(data)
    return [{"id": mid, "wa_id": chat_id, "name": name, "text": text, "kind": kind, "phone": phone, "ts": p.get("timestamp")}]


def _canonical(m: dict) -> None:
    """Find the phone number behind the chat id. Replies always go back to the SAME id the person wrote from (WAHA advice);
    get_or_create_session keeps one chat per person when the same number shows up as '@lid' and '@c.us'."""
    if provider() != "waha":
        m.setdefault("phone", m["wa_id"])
        return
    if not m.get("phone") and m["wa_id"].endswith("@lid"):
        m["phone"] = _lid_to_phone(m["wa_id"])


# ------------------------------------------------------------------ WAHA: behave like a person (anti-blocking)
_send_lock = threading.Lock()
_last_send = [0.0]


def _waha_post(path: str, body: dict, timeout: float = 8):
    s = get_settings()
    return httpx.post(f"{_waha_base()}{path}", timeout=timeout, headers=_waha_headers(), json={"session": s.waha_session, **body})


def waha_seen(chat_id: str) -> None:
    try:
        _waha_post("/api/sendSeen", {"chatId": chat_id})
    except Exception:
        pass


def _typing_seconds(body: str) -> float:
    s = get_settings()
    t = random.uniform(1.0, 2.0) + len(body) / random.uniform(25.0, 40.0)      # ~ a fast typist, never the same twice
    return max(s.waha_typing_min_seconds, min(s.waha_typing_max_seconds, t))


# ------------------------------------------------------------------ WAHA: account health (connection, capping, timelock)
_health = {"at": 0.0, "data": None}


def _timelock_active(v) -> bool:
    if not v:
        return False
    if isinstance(v, dict):
        if v.get("isActive") is False or v.get("active") is False:
            return False
        until = v.get("timeEnforcementEnds") or v.get("until") or v.get("expiresAt")
        if isinstance(until, (int, float)) and until < time.time() * (1000 if until > 1e11 else 1):
            return False
    return True


def waha_health(force: bool = False) -> dict:
    """WAHA session state + WhatsApp's own limits on the number (cached). level: ok | caution | danger | offline."""
    s = get_settings()
    if provider() != "waha" or not s.waha_url:
        return {"configured": False}
    if not force and _health["data"] and time.time() - _health["at"] < s.waha_health_cache_seconds:
        return _health["data"]
    out = {"configured": True, "session": s.waha_session, "status": None, "number": None, "name": None, "capping": None,
           "quota_used": None, "quota_total": None, "timelock": False, "level": "offline", "message": ""}
    try:
        r = httpx.get(f"{_waha_base()}/api/sessions/{quote(s.waha_session, safe='')}", headers=_waha_headers(), timeout=8)
        if r.status_code == 200:
            j = r.json() or {}
            me = j.get("me") or {}
            cap = me.get("messageCapping") or {}
            out.update(status=j.get("status"), number=phone_of(me.get("id")), name=me.get("pushName"),
                       capping=cap.get("cappingStatus"), quota_used=cap.get("usedQuota"), quota_total=cap.get("totalQuota"),
                       timelock=_timelock_active(me.get("reachoutTimelock")))
        else:
            out["message"] = f"WAHA answered HTTP {r.status_code}" + (" (check WAHA_API_KEY)" if r.status_code in (401, 403) else "")
    except Exception as e:
        out["message"] = f"WAHA not reachable ({type(e).__name__})"
    if out["status"] and out["status"] != "WORKING":
        out["level"], out["message"] = "offline", f"WhatsApp session is {out['status']}. Open the WAHA dashboard (do not log out)."
    elif out["status"] == "WORKING":
        if out["capping"] == "CAPPED":
            out["level"], out["message"] = "danger", "WhatsApp has CAPPED this number for new contacts. Only reply to people who write; do not restart or re-scan. It resets by itself."
        elif out["timelock"]:
            out["level"], out["message"] = "danger", "WhatsApp put a reach-out timelock on this number. Only reply to people who write; do not restart or re-scan. It lifts by itself."
        elif out["capping"] in ("FIRST_WARNING", "SECOND_WARNING"):
            out["level"], out["message"] = "caution", f"WhatsApp warning ({out['capping'].replace('_', ' ').lower()}): slow down. Staff/appointment messages now go only to patients who wrote in the last 24 hours."
        else:
            out["level"], out["message"] = "ok", "Connected. No WhatsApp limits on the number."
    _health.update(at=time.time(), data=out)
    return out


def _guard(r: dict) -> tuple[str, str | None]:
    """Last check before a WAHA send: 'send', 'fail' (reason shown in the Inbox) or 'defer' (try again in a few minutes)."""
    s = get_settings()
    sid = r.get("session_id")
    if not sid:
        return "send", None
    with conn() as c:
        q = fetch_one(c, """select (select max(created_at) from chat_messages where session_id=%(s)s and role='user') as last_in,
                                   (select count(*) from wa_outbox where session_id=%(s)s and status='sent' and sent_at > now() - interval '1 hour') as chat_hour,
                                   (select count(*) from wa_outbox where route=%(r)s and status='sent' and sent_at > now() - interval '1 hour') as total_hour""", {"s": sid, "r": route()})
        unanswered = fetch_one(c, "select count(*) as n from wa_outbox where session_id=%s and status='sent' and created_at > %s",
                               (sid, q["last_in"])) if q["last_in"] else {"n": 0}
    if not q["last_in"]:
        return "fail", "Not sent: this person has never written to the clinic on WhatsApp (the number only ever replies, to stay safe from a block)."
    days = s.waha_reply_window_days
    if waha_health()["level"] in ("caution", "danger"):
        days = 1                                                     # WhatsApp is warning us: be much stricter
    age = datetime.now(timezone.utc) - q["last_in"]
    if r.get("source") != "ai" and age > timedelta(days=days):
        return "fail", (f"Not sent: the patient last wrote {age.days} day(s) ago (limit {days}). Messaging people who went quiet "
                        "looks like spam to WhatsApp. Please call them, or wait until they write again.")
    if unanswered["n"] >= s.waha_max_unanswered:
        return "fail", (f"Not sent: already {unanswered['n']} messages since the patient's last reply. Wait for them to answer "
                        "(many messages in a row can get the number reported).")
    if q["chat_hour"] >= s.waha_max_per_chat_per_hour:
        return "fail", f"Not sent: safety limit of {s.waha_max_per_chat_per_hour} messages per chat per hour (protects the number from a block)."
    if q["total_hour"] >= s.waha_max_per_hour_total:
        return "defer", f"Waiting: the clinic number already sent {q['total_hour']} messages this hour (limit {s.waha_max_per_hour_total})."
    return "send", None


def _humanize_then_send(chat_id: str, body: str) -> tuple[str, str | None, str | None]:
    s = get_settings()
    if s.waha_typing:
        waha_seen(chat_id)
        try:
            _waha_post("/api/startTyping", {"chatId": chat_id})
        except Exception:
            pass
        time.sleep(_typing_seconds(body))
        try:
            _waha_post("/api/stopTyping", {"chatId": chat_id})
        except Exception:
            pass
    with _send_lock:                                         # never two sends at the same instant from the clinic number
        wait = s.waha_global_gap_seconds - (time.monotonic() - _last_send[0])
        if wait > 0:
            time.sleep(wait)
        out = _send_waha(chat_id, body)
        _last_send[0] = time.monotonic()
    return out


# ------------------------------------------------------------------ conversation <-> phone number
def get_or_create_session(c, wa_id: str, name: str | None, phone: str | None = None) -> dict:
    s = fetch_one(c, "select * from chat_sessions where wa_id=%s", (wa_id,))
    if s:
        return s
    phone = phone or phone_of(wa_id)
    if provider() == "waha" and normalize_phone(phone):
        # Same person, new id ('@c.us' <-> '@lid'): keep ONE chat and reply to the id they are using now.
        old = fetch_one(c, "select id from chat_sessions where wa_id is not null and contact_phone=%s order by last_message_at desc nulls last limit 1",
                        (normalize_phone(phone),))
        if old:
            c.execute("update chat_sessions set wa_id=%s where id=%s", (wa_id, old["id"]))
            return fetch_one(c, "select * from chat_sessions where id=%s", (old["id"],))
    row = c.execute("""insert into chat_sessions (wa_id, contact_phone, contact_name, state) values (%s,%s,%s,'{"channel":"whatsapp"}')
                       on conflict (wa_id) where wa_id is not null do nothing returning *""",
                    (wa_id, normalize_phone(phone) or phone, (name or None))).fetchone()
    s = row or fetch_one(c, "select * from chat_sessions where wa_id=%s", (wa_id,))
    # Meta has already proven this number belongs to the sender, so a number that matches a patient IS that patient
    # (there is no OTP box on WhatsApp): the chat is linked, marked registered and handled by staff (Human Only default).
    patient = fetch_one(c, "select id, full_name from patients where phone_normalized=%s", (normalize_phone(phone),)) if normalize_phone(phone) else None
    if patient:
        c.execute("update chat_sessions set verified_patient_id=%s, verified_at=now() where id=%s and verified_patient_id is null",
                  (patient["id"], s["id"]))
        convctl.identify(c, s["id"], phone, patient["full_name"], registered=True)
    return fetch_one(c, "select * from chat_sessions where id=%s", (s["id"],))


def is_new_message(c, message_id: str, wa_id: str) -> bool:
    return bool(c.execute("insert into wa_inbound (message_id, wa_id) values (%s,%s) on conflict do nothing returning 1",
                          (message_id, wa_id)).fetchone())


# ------------------------------------------------------------------ outbox
def enqueue(c, session_id, wa_id: str, body: str, source: str = "ai") -> None:
    """Queue a message for WhatsApp. Call inside the transaction that saves the chat message; then call kick() after commit."""
    if wa_id and body and body.strip():
        c.execute("insert into wa_outbox (session_id, wa_id, body, source, status, route) values (%s,%s,%s,%s,'queued',%s)",
                  (session_id, wa_id, body.strip()[:MAX_BODY], source, route()))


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


def _send_waha(chat_id: str, body: str) -> tuple[str, str | None, str | None]:
    s = get_settings()
    if "@" not in chat_id:
        chat_id += "@c.us"
    try:
        r = httpx.post(f"{_waha_base()}/api/sendText", timeout=20, headers=_waha_headers(),
                       json={"session": s.waha_session, "chatId": chat_id, "text": body, "linkPreview": False})
    except Exception as e:
        return "retry", None, type(e).__name__
    if r.status_code in (200, 201):
        try:
            j = r.json()
            mid = j.get("id") if isinstance(j, dict) else None
            return "sent", (mid.get("_serialized") if isinstance(mid, dict) else mid), None
        except Exception:
            return "sent", None, None
    msg = f"WAHA HTTP {r.status_code}: {r.text[:250]}"
    if any(k in r.text for k in ("463", "475", "CAPPED", "imelock")):
        # WhatsApp is limiting this number: do NOT retry/restart (WAHA docs); slow down instead.
        return "failed", None, "WhatsApp limited the clinic number (reach-out timelock / message capping). Wait before sending more. " + msg[:150]
    # 401/403 = wrong WAHA_API_KEY; 404 = unknown chat. 422/5xx/429 usually mean the session is (re)connecting: retry.
    if r.status_code in (422, 429) or r.status_code >= 500:
        return "retry", None, msg
    return "failed", None, msg


def _send(wa_id: str, body: str) -> tuple[str, str | None, str | None]:
    """-> ('sent'|'retry'|'failed', whatsapp message id, error text)."""
    if provider() == "waha":
        return _send_waha(wa_id, body)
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
    waha = provider() == "waha"
    me = route()
    busy = ("and wa_id not in (select wa_id from wa_outbox where route=%(r)s and status='sending' and claimed_at >= now() - interval '2 minutes')"
            if waha else "")                                  # WAHA: one chat is sent by one worker at a time, in order
    with conn() as c:
        rows = fetch_all(c, f"""update wa_outbox set status='sending', claimed_at=now(), attempts=attempts+1 where id in (
                                 select id from wa_outbox
                                 where route=%(r)s
                                   and ((status='queued' and next_attempt_at <= now()) or (status='sending' and claimed_at < now() - interval '2 minutes'))
                                 {busy}
                                 order by created_at limit %(n)s for update skip locked) returning id, session_id, wa_id, body, source, attempts, created_at""",
                         {"r": me, "n": limit})
    if not waha:
        return _deliver(rows, _send)
    groups: dict[str, list] = {}
    for r in sorted(rows, key=lambda r: r["created_at"]):
        groups.setdefault(r["wa_id"], []).append(r)
    results = []

    def run(g):
        try:
            results.append(_deliver(g, _humanize_then_send, gap=True))
        except Exception:
            log.exception("WhatsApp (WAHA) delivery failed; the messages are retried after 2 minutes")
    threads = [threading.Thread(target=run, args=(g,), daemon=True) for g in groups.values()]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return sum(results)


def _deliver(rows: list, sender, gap: bool = False) -> int:
    s = get_settings()
    sent = 0
    for i, r in enumerate(rows):
        if gap:
            verdict, why = _guard(r)
            if verdict == "fail":
                with conn() as c:
                    c.execute("update wa_outbox set status='failed', error=%s where id=%s", (why, r["id"]))
                log.info("WhatsApp message held back: %s", why)
                continue
            if verdict == "defer":
                with conn() as c:
                    c.execute("update wa_outbox set status='queued', error=%s, attempts=greatest(attempts-1,0), next_attempt_at=now() + interval '3 minutes' where id = any(%s)",
                              (why, [x["id"] for x in rows[i:]]))
                break
            if i:
                time.sleep(random.uniform(s.waha_gap_min_seconds, s.waha_gap_max_seconds))
        status, mid, err = sender(r["wa_id"], r["body"])
        with conn() as c:
            if status == "sent":
                c.execute("update wa_outbox set status='sent', sent_at=now(), wa_message_id=%s, error=null where id=%s", (mid, r["id"]))
                sent += 1
            elif status == "retry" and r["attempts"] < MAX_ATTEMPTS:
                wait = timedelta(seconds=min(300, 5 * 3 ** (r["attempts"] - 1)))
                c.execute("update wa_outbox set status='queued', error=%s, next_attempt_at=%s where id=%s",
                          (err, datetime.now(timezone.utc) + wait, r["id"]))
                if gap:                                     # keep the order: the rest of this chat waits for this one
                    rest = [x["id"] for x in rows[i + 1:]]
                    if rest:
                        c.execute("update wa_outbox set status='queued', attempts=greatest(attempts-1,0), next_attempt_at=%s where id = any(%s)",
                                  (datetime.now(timezone.utc) + wait + timedelta(seconds=1), rest))
                    break
            else:
                c.execute("update wa_outbox set status='failed', error=%s where id=%s", (err, r["id"]))
                log.warning("WhatsApp message not delivered: %s", err)
    return sent


def _save_only(sess: dict, text: str) -> None:
    with conn() as c:
        c.execute("insert into chat_messages (session_id, role, content) values (%s,'user',%s)", (sess["id"], text))
        c.execute("update chat_sessions set last_message_at=now() where id=%s", (sess["id"],))


def _hold_back(m: dict, sess: dict) -> bool:
    """WAHA safety before any auto-reply. True = the message was saved for staff, the bot stays silent."""
    s = get_settings()
    text = m["text"] or f"[{m['kind']} message]"
    ts = m.get("ts")
    if isinstance(ts, (int, float)) and ts > 0:
        age_min = (time.time() - (ts / 1000 if ts > 1e11 else ts)) / 60
        if age_min > s.waha_max_message_age_minutes:
            # e.g. WAHA was down and now delivers a backlog: answering dozens of old chats at once looks like a spam burst.
            _save_only(sess, text)
            log.info("WhatsApp message %.0f min old: saved for staff, no auto-reply", age_min)
            return True
    with conn() as c:
        # counted on ARRIVAL (wa_inbound, written before any processing), so a fast burst is caught immediately
        n = fetch_one(c, "select count(*) as n from wa_inbound where wa_id=%s and received_at > now() - interval '5 minutes'",
                      (m["wa_id"],))["n"]
    if n < s.waha_loop_messages:
        return False
    _save_only(sess, text)                                           # staff see everything
    if sess["mode"] in ("ai_auto", "shared"):
        # Probably another bot or a flood: stop the AI for this chat so two bots never ping-pong. Staff decide.
        try:
            with conn() as c:
                convctl.set_mode(c, sess["id"], "human_only", "system", note="auto_flood_guard")
            log.warning("WhatsApp chat %s: %s messages in 5 min, AI stopped for this chat", sess["id"], n)
        except Exception:
            log.exception("flood guard could not change the mode")
    return True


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
        _canonical(m)                                                    # WAHA: may ask the gateway for the number behind an @lid
        with conn() as c:
            sess = get_or_create_session(c, m["wa_id"], m["name"], m.get("phone"))
        try:
            sa.rate_limit(f"wa:{m['wa_id']}", get_settings().whatsapp_messages_per_minute, 60)
        except Exception:
            return                                                       # someone flooding: ignore the excess
        if provider() == "waha" and _hold_back(m, sess):
            return
        if provider() == "waha" and get_settings().waha_typing and sess["mode"] in ("ai_auto", "shared"):
            waha_seen(m["wa_id"])                                        # "send seen before processing" (WAHA anti-blocking)
        if not m["text"]:                                                # photo, voice note, location...
            lang = sess["language"] or "en"
            with conn() as c:
                c.execute("insert into chat_messages (session_id, role, content) values (%s,'user',%s)", (sess["id"], f"[{m['kind']} message]"))
                c.execute("update chat_sessions set last_message_at=now() where id=%s", (sess["id"],))
                recent = fetch_one(c, """select 1 as x from chat_messages where session_id=%s and intent='wa_unsupported'
                                         and created_at > now() - interval '10 minutes' limit 1""", (sess["id"],))
                if sess["mode"] in ("ai_auto", "shared") and convctl.global_enabled(c) and not recent:   # one notice per 10 min, not one per photo
                    note = i18n.t("wa_unsupported", lang)
                    c.execute("insert into chat_messages (session_id, role, content, intent) values (%s,'assistant',%s,'wa_unsupported')", (sess["id"], note))
                    enqueue(c, sess["id"], m["wa_id"], note, "ai")
            kick()
            return
        out = chat_service.process_message(sess["id"], m["text"], channel="whatsapp", sender_phone=m.get("phone"))
        if out.get("reply"):
            with conn() as c:
                enqueue(c, sess["id"], m["wa_id"], out["text"] or out["reply"], "ai")
        kick()
    except Exception:
        log.exception("WhatsApp inbound handling failed")
