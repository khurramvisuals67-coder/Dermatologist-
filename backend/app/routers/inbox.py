"""Staff inbox: see every chat, reply by hand, take over, hand back to the AI, assign, and the global AI switch.
Every route needs the staff login. All state lives in Supabase (chat_sessions / chat_messages / conversation_events)."""
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..db import conn, fetch_all, fetch_one
from ..security import require_staff
from ..services import convctl, whatsapp

router = APIRouter(prefix="/api", tags=["inbox (staff)"], dependencies=[Depends(require_staff)])


def _actor(c, claimed: str | None, login: str) -> str:
    """One shared login for the demo, so the staff member picks who they are in the inbox. Only real staff names are accepted."""
    if claimed and fetch_one(c, "select 1 x from staff_members where name=%s and is_active", (claimed,)):
        return claimed
    return login.title()


def _errors(fn):
    try:
        return fn()
    except convctl.ConvError as e:
        raise HTTPException(e.status, str(e))


# ----------------------------------------------------------------------------- global switch
class AiSwitch(BaseModel):
    enabled: bool


@router.get("/ai")
def ai_status():
    with conn() as c:
        return {"enabled": convctl.global_enabled(c)}


@router.put("/ai")
def ai_switch(body: AiSwitch, login: str = Depends(require_staff)):
    with conn() as c:
        convctl.set_global(c, body.enabled, login)
        return {"enabled": convctl.global_enabled(c)}


# ----------------------------------------------------------------------------- staff members
class StaffIn(BaseModel):
    name: str = Field(min_length=2, max_length=40)


@router.get("/staff-members")
def staff_members():
    with conn() as c:
        return fetch_all(c, "select id, name from staff_members where is_active order by name")


@router.post("/staff-members", status_code=201)
def add_staff(body: StaffIn):
    name = " ".join(body.name.split())
    with conn() as c:
        c.execute("insert into staff_members (name) values (%s) on conflict (name) do update set is_active=true", (name,))
    return {"name": name}


# ----------------------------------------------------------------------------- conversations
@router.get("/inbox")
def inbox(view: str = "all", q: str | None = Query(default=None, max_length=80), me: str | None = None):
    with conn() as c:
        return convctl.list_conversations(c, view, me, q)


@router.get("/inbox/counts")
def counts():
    with conn() as c:
        return convctl.inbox_counts(c)


@router.get("/inbox/{sid}")
def conversation(sid: uuid.UUID):
    with conn() as c:
        r = convctl.get_conversation(c, sid)
        if not r or r["last_message_at"] is None:
            raise HTTPException(404, "Conversation not found.")
        return r


@router.get("/inbox/{sid}/messages")
def messages(sid: uuid.UUID, after_seq: int = 0):
    """The full thread, including staff messages. `events` is the audit trail (takeovers, mode changes, assignments)."""
    with conn() as c:
        msgs = fetch_all(c, """select seq, role, content, intent, sender, created_at from chat_messages
                               where session_id=%s and seq > %s and role <> 'system' order by seq limit 500""", (sid, after_seq))
        ev = fetch_all(c, "select actor, action, detail, created_at from conversation_events where session_id=%s order by created_at", (sid,))
        failed = fetch_all(c, """select body, error, created_at from wa_outbox where session_id=%s and status='failed'
                                 order by created_at desc limit 3""", (sid,))
        return {"messages": msgs, "events": ev, "conversation": convctl.get_conversation(c, sid), "failed_deliveries": failed}


class ReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    actor: str | None = None


@router.post("/inbox/{sid}/reply", status_code=201)
def reply(sid: uuid.UUID, body: ReplyIn, login: str = Depends(require_staff)):
    with conn() as c:
        who = _actor(c, body.actor, login)
        res = _errors(lambda: convctl.staff_reply(c, sid, body.text, who))
    whatsapp.kick()                                  # send now (after the commit); the scheduler retries if it fails
    return res


class ModeIn(BaseModel):
    mode: Literal["ai_auto", "human_only", "ai_paused", "shared"]
    paused_minutes: int | None = Field(default=None, ge=1, le=1440)
    actor: str | None = None


@router.post("/inbox/{sid}/mode")
def mode(sid: uuid.UUID, body: ModeIn, login: str = Depends(require_staff)):
    with conn() as c:
        who = _actor(c, body.actor, login)
        return _errors(lambda: convctl.set_mode(c, sid, body.mode, who, body.paused_minutes))


class ActorIn(BaseModel):
    actor: str | None = None


@router.post("/inbox/{sid}/takeover")
def takeover(sid: uuid.UUID, body: ActorIn, login: str = Depends(require_staff)):
    with conn() as c:
        return _errors(lambda: convctl.take_over(c, sid, _actor(c, body.actor, login)))


@router.post("/inbox/{sid}/return-to-ai")
def return_to_ai(sid: uuid.UUID, body: ActorIn, login: str = Depends(require_staff)):
    with conn() as c:
        return _errors(lambda: convctl.return_to_ai(c, sid, _actor(c, body.actor, login)))


class AssignIn(BaseModel):
    assignee: str | None = None
    actor: str | None = None


@router.post("/inbox/{sid}/assign")
def assign(sid: uuid.UUID, body: AssignIn, login: str = Depends(require_staff)):
    with conn() as c:
        return _errors(lambda: convctl.assign(c, sid, body.assignee or None, _actor(c, body.actor, login)))


@router.post("/inbox/{sid}/read")
def read(sid: uuid.UUID):
    with conn() as c:
        convctl.mark_read(c, sid)
    return {"ok": True}
