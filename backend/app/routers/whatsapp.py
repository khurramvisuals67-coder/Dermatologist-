"""WhatsApp Cloud API webhook (public: Meta calls it). Protected by the verify token (setup) and Meta's request signature."""
import json
import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from ..config import get_settings
from ..security import require_staff
from ..services import whatsapp as wa

router = APIRouter(prefix="/api/whatsapp", tags=["whatsapp (Meta / WAHA webhooks)"])
log = logging.getLogger("clinicflow.whatsapp")


@router.get("/webhook")
def verify(mode: str | None = Query(default=None, alias="hub.mode"), token: str | None = Query(default=None, alias="hub.verify_token"),
           challenge: str | None = Query(default=None, alias="hub.challenge")):
    """Meta's one-time check when you press 'Verify and save': echo the challenge if the verify token matches ours."""
    expected = get_settings().whatsapp_verify_token
    if mode == "subscribe" and expected and token == expected and challenge is not None:
        return PlainTextResponse(challenge)
    raise HTTPException(403, "Verification failed")


@router.post("/webhook")
async def receive(request: Request, background: BackgroundTasks):
    """Answer 200 immediately (Meta retries slow webhooks) and do the real work in the background."""
    s = get_settings()
    if not s.whatsapp_app_secret:
        raise HTTPException(503, "WhatsApp is not configured (WHATSAPP_APP_SECRET missing).")
    raw = await request.body()
    if not wa.valid_signature(raw, request.headers.get("x-hub-signature-256")):
        raise HTTPException(403, "Bad signature")
    try:
        payload = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "Invalid JSON")
    if payload.get("object") != "whatsapp_business_account":
        return {"ok": True}
    messages = wa.extract_messages(payload)
    if messages:
        background.add_task(wa.handle_batch, messages)
    return {"ok": True}


@router.post("/waha")
async def receive_waha(request: Request, background: BackgroundTasks, token: str | None = Query(default=None)):
    """Webhook for a self-hosted WAHA gateway (WHATSAPP_HOOK_URL on the WAHA service points here)."""
    if not get_settings().waha_webhook_secret:
        raise HTTPException(503, "WAHA is not configured (WAHA_WEBHOOK_SECRET missing).")
    raw = await request.body()
    if not wa.waha_valid(raw, request.headers.get("x-webhook-hmac"), token):
        raise HTTPException(403, "Bad signature")
    try:
        event = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "Invalid JSON")
    if event.get("event") == "session.status":
        log.info("WAHA session %s: %s", event.get("session"), (event.get("payload") or {}).get("status"))
    messages = wa.waha_extract(event) if isinstance(event, dict) else []
    if messages:
        background.add_task(wa.handle_batch, messages)
    return {"ok": True}


@router.get("/link")
def chat_link():
    """Public: the clinic's WhatsApp 'click to chat' link (wa.me), so patients always write first. Only when WAHA is connected."""
    h = wa.waha_health()
    if not h.get("configured") or h.get("status") != "WORKING" or not h.get("number"):
        return {"available": False}
    return {"available": True, "number": h["number"], "link": f"https://wa.me/{h['number']}?text=Hi"}


@router.get("/status", dependencies=[Depends(require_staff)])
def status(refresh: bool = False):
    """Staff: connection and WhatsApp's limits on the number (capping / reach-out timelock), plus what the bot held back."""
    from ..db import conn, fetch_one
    h = wa.waha_health(force=refresh)
    with conn() as c:
        q = fetch_one(c, """select count(*) filter (where status='sent' and sent_at > now() - interval '1 hour') as sent_hour,
                                   count(*) filter (where status='failed' and created_at > now() - interval '24 hours') as held_24h,
                                   count(*) filter (where status in ('queued','pending','sending')) as queued from wa_outbox where route=%s""", (wa.route(),))
    s = get_settings()
    return {**h, "provider": wa.provider(), **q, "limit_hour": s.waha_max_per_hour_total}
