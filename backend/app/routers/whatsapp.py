"""WhatsApp Cloud API webhook (public: Meta calls it). Protected by the verify token (setup) and Meta's request signature."""
import json
import logging

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

from ..config import get_settings
from ..services import whatsapp as wa

router = APIRouter(prefix="/api/whatsapp", tags=["whatsapp (Meta webhook)"])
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
