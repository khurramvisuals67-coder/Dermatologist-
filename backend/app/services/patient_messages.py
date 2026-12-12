"""Messages the CLINIC's actions send into the patient's own chat (approve / reschedule / cancel).
Fixed, translated strings only; no LLM. Written as an assistant message into the chat the appointment was requested from,
so the patient sees it when the chat page polls (or the next time they open it)."""
from ..db import fetch_one
from . import i18n
from .textfmt import fmt_date, fmt_time, ref


def post_update(c, appt: dict, kind: str, reason: str | None = None) -> None:
    sid = appt.get("chat_session_id")
    if not sid:
        return
    sess = fetch_one(c, "select language from chat_sessions where id=%s", (sid,))
    if not sess:
        return
    lang = sess["language"] or "en"
    phone = (fetch_one(c, "select value #>> '{}' v from clinic_settings where key='contact_number'") or {}).get("v") or "the clinic"
    key = {"confirmed": "upd_confirmed", "cancelled": "upd_cancelled", "rescheduled": "upd_rescheduled", "no_show": "upd_noshow"}.get(kind)
    if not key:
        return
    when = dict(date=fmt_date(appt["appointment_date"]), time=fmt_time(appt["start_time"].strftime("%H:%M")), ref=ref(appt["id"]), phone=phone)
    text = i18n.t(key, lang, **when)
    if kind == "cancelled" and reason:
        text += " " + i18n.t("upd_reason", lang, reason=reason)
    c.execute("insert into chat_messages (session_id, role, content, intent, record_ids) values (%s,'assistant',%s,'appointment_update',%s)",
              (sid, text, '{"appointment_id": "%s"}' % appt["id"]))
    c.execute("update chat_sessions set last_message_at=now() where id=%s", (sid,))
    from . import whatsapp
    whatsapp.enqueue_for_session(c, sid, text, "system")             # confirmed / cancelled / rescheduled reaches WhatsApp too
