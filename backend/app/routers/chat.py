"""PRIVATE patient-chat API. Every call needs the session id AND the secret token (header X-Session-Token) issued when the
session was created. Wrong id / wrong token / expired session all return the same 404."""
import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field

from .. import session_auth as sa
from ..config import get_settings
from ..db import conn, fetch_all
from ..services import chat as chat_service
from ..services import i18n

router = APIRouter(prefix="/api/chat", tags=["patient chat (private)"])


class MessageIn(BaseModel):
    session_id: uuid.UUID
    message: str = Field(min_length=1, max_length=1000)
    # "whatsapp" = text-only channel: booking is asked step by step and the reply's `text` field holds everything
    # (cards + numbered options). A WhatsApp adapter passes the sender's number so the patient isn't asked for it.
    channel: Literal["web", "whatsapp"] = "web"
    sender_phone: str | None = Field(default=None, max_length=20)


class VerifyIn(BaseModel):
    session_id: uuid.UUID
    phone: str = Field(min_length=5, max_length=20)
    code: str = Field(min_length=1, max_length=12)


class BookIn(BaseModel):
    session_id: uuid.UUID
    name: str = Field(min_length=2, max_length=80)
    phone: str = Field(min_length=5, max_length=20)
    concern: str | None = Field(default=None, max_length=300)
    treatment_id: uuid.UUID | None = None
    doctor_id: uuid.UUID
    date: date
    start: str = Field(pattern=r"^\d{2}:\d{2}$")
    note: str | None = Field(default=None, max_length=500)


@router.post("/sessions")
def create_session(request: Request):
    s = get_settings()
    sa.rate_limit(f"newsess:{sa.client_ip(request)}", s.rate_limit_new_sessions_per_hour, 3600)
    token, h = sa.new_token()
    with conn() as c:
        sid = c.execute("insert into chat_sessions (token_hash) values (%s) returning id", (h,)).fetchone()["id"]
    return {"session_id": str(sid), "token": token}


def _guard(request: Request, session_id, token, c, kind: str = "msg", per_minute: int | None = None):
    s = get_settings()
    sa.rate_limit(f"ip:{sa.client_ip(request)}", s.rate_limit_ip_per_minute, 60)
    sess = sa.load_session(c, session_id, token)
    sa.rate_limit(f"{kind}:{session_id}", per_minute or s.rate_limit_messages_per_minute, 60)   # separate budget per kind of call
    return sess


@router.post("/message")
def send_message(body: MessageIn, request: Request, x_session_token: str | None = Header(default=None)):
    text = body.message.strip()
    if not text:
        raise HTTPException(422, "Empty message")
    with conn() as c:
        _guard(request, body.session_id, x_session_token, c)
    return chat_service.process_message(body.session_id, text, body.channel, body.sender_phone)


@router.post("/book")
def book(body: BookIn, request: Request, x_session_token: str | None = Header(default=None)):
    """The single booking form. Validated and re-checked server side; the slot is locked inside create_appointment."""
    with conn() as c:
        _guard(request, body.session_id, x_session_token, c, kind="book", per_minute=10)
        try:
            return chat_service.book_from_form(c, body.session_id, {
                "name": body.name, "phone": body.phone, "concern": body.concern,
                "treatment_id": str(body.treatment_id) if body.treatment_id else None,
                "doctor_id": str(body.doctor_id), "date": body.date, "start": body.start, "note": body.note})
        except chat_service.FormError as e:
            raise HTTPException(e.status, str(e))


@router.post("/verify")
def verify(body: VerifyIn, request: Request, x_session_token: str | None = Header(default=None)):
    """LOCAL TEST identity check (phone + test code). Not production authentication. Attempts are limited."""
    s = get_settings()
    with conn() as c:
        sess = _guard(request, body.session_id, x_session_token, c)
        sa.rate_limit(f"verify:{body.session_id}", s.verify_attempts_per_10_min, 600)
        sa.rate_limit(f"verifyip:{sa.client_ip(request)}", s.verify_attempts_per_10_min * 3, 600)
        res = chat_service.verify_session(c, body.session_id, body.phone, body.code, s.patient_test_otp)
    if not res["ok"]:
        raise HTTPException(403, "Verification failed. Check the phone number and the test code.")
    return {"ok": True, "message": i18n.t("verified_ok", sess["language"] or "en")}


@router.get("/sessions/{session_id}/messages")
def history(session_id: uuid.UUID, request: Request, after_seq: int = 0, x_session_token: str | None = Header(default=None)):
    """Messages of THIS session only. `after_seq` lets the page poll cheaply for messages the clinic triggers
    (appointment approved / cancelled / rescheduled)."""
    with conn() as c:
        _guard(request, session_id, x_session_token, c, kind="hist", per_minute=60)
        return fetch_all(c, """select seq, role, content, intent, sender, created_at from chat_messages
                               where session_id=%s and seq > %s and role <> 'system' order by seq limit 200""", (session_id, after_seq))


class IdentifyIn(BaseModel):
    session_id: uuid.UUID
    phone: str = Field(min_length=5, max_length=20)
    name: str | None = Field(default=None, max_length=80)


@router.post("/identify")
def identify(body: IdentifyIn, request: Request, x_session_token: str | None = Header(default=None)):
    """DEMO stand-in for WhatsApp, where the sender's number is known automatically. It only tells the clinic who is writing
    (and so which default mode applies); it never reveals patient data - that still needs /verify."""
    from ..services import convctl
    from ..services.clinic import normalize_phone
    with conn() as c:
        _guard(request, body.session_id, x_session_token, c, kind="ident", per_minute=10)
        if not normalize_phone(body.phone):
            raise HTTPException(422, "That does not look like a Pakistani mobile number (03XX XXXXXXX).")
        r = convctl.identify(c, body.session_id, body.phone, (body.name or "").strip() or None)
    return {"ok": True, "registered": r["registered"], "mode": r["mode"]}
