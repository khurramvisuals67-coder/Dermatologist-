"""AI / human conversation control.

ONE function decides whether the AI may answer: `gate()`. The chat pipeline calls it twice per patient message
(before the AI is asked, and again before its answer is saved/shown), and staff actions use the same row lock, so a
takeover can never be overtaken by a late AI answer.

Modes
  ai_auto     the AI answers every message
  human_only  the AI never answers; staff reply by hand (default for registered patients)
  ai_paused   the AI is silent for now, optionally until `paused_until`, then it resumes (treated as ai_auto)
  shared      the AI answers and staff may write too; the AI stays silent for a message once staff already replied to it
Global switch (clinic_settings.ai_global_enabled): false silences the AI everywhere and leaves every mode untouched.
"""
import json
from datetime import datetime, timedelta, timezone

from ..db import fetch_all, fetch_one
from .clinic import normalize_phone

MODES = ("ai_auto", "human_only", "ai_paused", "shared")
MODE_LABEL = {"ai_auto": "AI Automatic", "human_only": "Human Only", "ai_paused": "AI Paused", "shared": "Shared AI + Human"}


# ------------------------------------------------------------------ global switch (never cached: a pause must act instantly)
def global_enabled(c) -> bool:
    r = fetch_one(c, "select value from clinic_settings where key='ai_global_enabled'")
    return True if r is None else r["value"] is not False


def set_global(c, enabled: bool, actor: str) -> None:
    c.execute("""insert into clinic_settings (key, value, is_confirmed, note) values ('ai_global_enabled', %s::jsonb, true,
                 'Master AI switch. false = the AI answers nobody; conversation modes are kept.')
                 on conflict (key) do update set value = excluded.value, is_confirmed = true""", (json.dumps(enabled),))


# ------------------------------------------------------------------ the gate
def effective_mode(sess: dict) -> str:
    """The stored mode, except that an expired timed pause counts as ai_auto."""
    if sess["mode"] == "ai_paused" and sess.get("paused_until") and sess["paused_until"] <= datetime.now(timezone.utc):
        return "ai_auto"
    return sess["mode"]


def gate(c, sess: dict, user_seq: int | None) -> dict:
    """May the AI answer the patient message `user_seq`? Call it on a freshly loaded, row-locked session."""
    if not global_enabled(c):
        return {"allowed": False, "reason": "global_off", "mode": sess["mode"]}
    m = effective_mode(sess)
    if m in ("human_only", "ai_paused"):
        return {"allowed": False, "reason": m, "mode": sess["mode"]}
    if user_seq is not None and fetch_one(c, "select 1 x from chat_messages where session_id=%s and role='staff' and seq > %s limit 1",
                                          (sess["id"], user_seq)):
        return {"allowed": False, "reason": "staff_replied", "mode": sess["mode"]}
    return {"allowed": True, "reason": None, "mode": sess["mode"]}


# ------------------------------------------------------------------ identity -> default mode
def default_mode_for(registered: bool) -> str:
    return "human_only" if registered else "ai_auto"


def identify(c, session_id, phone: str | None = None, name: str | None = None, registered: bool | None = None) -> dict | None:
    """A contact became known (typed phone, verified, booked, or - later - the WhatsApp number). Stores it and, unless staff
    chose a mode by hand, applies the default: registered patients -> human_only, unknown contacts -> ai_auto.
    `registered=None` means: look the phone up among existing patients."""
    norm = normalize_phone(phone) if phone else None
    sess = fetch_one(c, "select * from chat_sessions where id=%s for update", (session_id,))
    if not sess:
        return None
    patient = fetch_one(c, "select id, full_name from patients where phone_normalized=%s", (norm,)) if norm else None
    if registered is None:
        registered = bool(patient)
    sets, vals = [], []
    if norm and norm != sess["contact_phone"]:
        sets.append("contact_phone=%s"); vals.append(norm)
    cname = name or (patient["full_name"] if patient else None)
    if cname and not sess["contact_name"]:
        sets.append("contact_name=%s"); vals.append(cname)
    if registered and not sess["is_registered"]:
        sets.append("is_registered=true")
    if patient and not sess["patient_id"]:
        sets.append("patient_id=%s"); vals.append(patient["id"])
    new_mode = None
    if sess["mode_source"] == "default" and registered:
        new_mode = default_mode_for(True)
        if sess["mode"] != new_mode:
            sets.append("mode=%s"); vals.append(new_mode)
    if sets:
        c.execute(f"update chat_sessions set {', '.join(sets)} where id=%s", (*vals, session_id))
        if new_mode and sess["mode"] != new_mode:
            log_event(c, session_id, "system", "mode_default", {"from": sess["mode"], "to": new_mode, "reason": "registered patient"})
    return {"registered": registered, "mode": new_mode or sess["mode"]}


def log_event(c, session_id, actor: str, action: str, detail: dict | None = None) -> None:
    c.execute("insert into conversation_events (session_id, actor, action, detail) values (%s,%s,%s,%s)",
              (session_id, actor, action, json.dumps(detail) if detail is not None else None))


# ------------------------------------------------------------------ staff actions (all lock the session row first)
class ConvError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _lock(c, session_id) -> dict:
    sess = fetch_one(c, "select * from chat_sessions where id=%s for update", (session_id,))
    if not sess or sess["last_message_at"] is None:
        raise ConvError("Conversation not found.", 404)
    return sess


def set_mode(c, session_id, mode: str, actor: str, paused_minutes: int | None = None, note: str | None = None) -> dict:
    if mode not in MODES:
        raise ConvError("Unknown mode.")
    sess = _lock(c, session_id)
    until = None
    if mode == "ai_paused" and paused_minutes:
        until = datetime.now(timezone.utc) + timedelta(minutes=int(paused_minutes))
    c.execute("update chat_sessions set mode=%s, mode_source='staff', paused_until=%s where id=%s", (mode, until, session_id))
    log_event(c, session_id, actor, note or "mode_changed", {"from": sess["mode"], "to": mode, "paused_minutes": paused_minutes})
    return get_conversation(c, session_id)


def take_over(c, session_id, actor: str) -> dict:
    """Staff take the conversation: the AI is paused (no timer) and it is assigned to them unless someone else has it."""
    sess = _lock(c, session_id)
    c.execute("""update chat_sessions set mode='ai_paused', mode_source='staff', paused_until=null,
                 assigned_to=coalesce(assigned_to, %s), assigned_at=coalesce(assigned_at, now()) where id=%s""", (actor, session_id))
    log_event(c, session_id, actor, "takeover", {"from": sess["mode"]})
    return get_conversation(c, session_id)


def return_to_ai(c, session_id, actor: str) -> dict:
    sess = _lock(c, session_id)
    c.execute("update chat_sessions set mode='ai_auto', mode_source='staff', paused_until=null where id=%s", (session_id,))
    log_event(c, session_id, actor, "returned_to_ai", {"from": sess["mode"]})
    return get_conversation(c, session_id)


def assign(c, session_id, assignee: str | None, actor: str) -> dict:
    _lock(c, session_id)
    if assignee:
        if not fetch_one(c, "select 1 x from staff_members where name=%s and is_active", (assignee,)):
            raise ConvError("Unknown staff member.")
    c.execute("update chat_sessions set assigned_to=%s, assigned_at=%s where id=%s", (assignee, datetime.now(timezone.utc) if assignee else None, session_id))
    log_event(c, session_id, actor, "assigned", {"to": assignee})
    return get_conversation(c, session_id)


def staff_reply(c, session_id, text: str, actor: str) -> dict:
    """Staff write to the patient. Replying while the AI is automatic is a takeover (the AI pauses), so it cannot talk
    over the person who just answered. In shared mode the AI keeps its role but stays quiet for the message answered."""
    text = text.strip()
    if not text:
        raise ConvError("Write a message first.")
    sess = _lock(c, session_id)
    msg = fetch_one(c, """insert into chat_messages (session_id, role, content, intent, sender) values (%s,'staff',%s,'staff_reply',%s)
                          returning seq, created_at""", (session_id, text[:2000], actor))
    mode = effective_mode(sess)
    changed = None
    if mode == "ai_auto":
        c.execute("""update chat_sessions set mode='ai_paused', mode_source='staff', paused_until=null,
                     assigned_to=coalesce(assigned_to, %s), assigned_at=coalesce(assigned_at, now()) where id=%s""", (actor, session_id))
        log_event(c, session_id, actor, "takeover", {"from": "ai_auto", "by": "reply"})
        changed = "ai_paused"
    elif not sess["assigned_to"]:
        c.execute("update chat_sessions set assigned_to=%s, assigned_at=now() where id=%s", (actor, session_id))
    c.execute("update chat_sessions set last_message_at=now(), staff_read_seq=greatest(staff_read_seq, %s) where id=%s", (msg["seq"], session_id))
    from . import whatsapp
    whatsapp.enqueue_for_session(c, session_id, text, "staff")        # a WhatsApp patient receives it on WhatsApp
    return {"seq": msg["seq"], "mode_changed_to": changed}


def mark_read(c, session_id) -> None:
    c.execute("""update chat_sessions set staff_read_seq = coalesce((select max(seq) from chat_messages
                 where session_id=%s), 0) where id=%s""", (session_id, session_id))


# ------------------------------------------------------------------ reads
_SELECT = """
select s.id, (s.wa_id is not null) as is_whatsapp, s.contact_name, s.contact_phone, s.is_registered, s.patient_id, s.language, s.mode, s.mode_source, s.paused_until,
       s.assigned_to, s.assigned_at, s.last_message_at, s.created_at, p.full_name as patient_name,
       (select count(*) from chat_messages m where m.session_id=s.id and m.role='user' and m.seq > s.staff_read_seq) as unread,
       (select m.content from chat_messages m where m.session_id=s.id and m.role in ('user','assistant','staff')
         order by m.seq desc limit 1) as last_text,
       (select m.role from chat_messages m where m.session_id=s.id and m.role in ('user','assistant','staff')
         order by m.seq desc limit 1) as last_role
from chat_sessions s left join patients p on p.id = s.patient_id
"""


def _shape(r: dict, ai_on: bool) -> dict:
    r = dict(r)
    eff = effective_mode(r)
    r["effective_mode"] = eff
    r["mode_label"] = MODE_LABEL[r["mode"]]
    # the AI will answer the next patient message only if the switch is on and the mode allows it
    r["ai_will_reply"] = ai_on and eff in ("ai_auto", "shared")
    # a patient is waiting when their last message is unanswered and the AI will not answer it
    r["needs_staff"] = r["last_role"] == "user" and not r["ai_will_reply"]
    r["last_text"] = (r["last_text"] or "")[:140]
    return r


def list_conversations(c, view: str = "all", me: str | None = None, q: str | None = None, limit: int = 100) -> list[dict]:
    ai_on = global_enabled(c)
    rows = fetch_all(c, _SELECT + " where s.last_message_at is not null order by s.last_message_at desc limit %s", (min(limit, 300),))
    out = [_shape(r, ai_on) for r in rows]
    if q:
        ql = q.lower()
        out = [r for r in out if ql in " ".join(str(r.get(k) or "") for k in ("contact_name", "contact_phone", "patient_name", "last_text")).lower()]
    if view == "unread":
        out = [r for r in out if r["unread"]]
    elif view == "mine":
        out = [r for r in out if r["assigned_to"] == me]
    elif view == "unassigned":
        out = [r for r in out if not r["assigned_to"]]
    elif view == "needs_reply":
        out = [r for r in out if r["needs_staff"]]
    elif view in MODES:
        out = [r for r in out if r["mode"] == view]
    return out


def get_conversation(c, session_id) -> dict | None:
    r = fetch_one(c, _SELECT + " where s.id=%s", (session_id,))
    return _shape(r, global_enabled(c)) if r else None


def inbox_counts(c) -> dict:
    r = fetch_one(c, """select count(*) filter (where unread > 0) as unread from (
                          select (select count(*) from chat_messages m where m.session_id=s.id and m.role='user' and m.seq > s.staff_read_seq) as unread
                          from chat_sessions s where s.last_message_at is not null) x""")
    return {"unread": r["unread"], "ai_enabled": global_enabled(c)}
