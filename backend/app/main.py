"""ClinicFlow AI backend (FastAPI): website chat, dashboard, WhatsApp webhook."""
import logging
from contextlib import asynccontextmanager

import psycopg
import psycopg_pool
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from . import scheduler
from .config import get_settings
from .db import clear_ref_cache, close_pool, conn, fetch_one, init_pool
from .routers import admin, auth, chat, inbox, public, staff, whatsapp
from .services import llm

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("clinicflow")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_pool()
    s = get_settings()
    sched = scheduler.start_background() if s.scheduler_enabled else None
    log.info("LLM mode: %s | scheduler: %s", llm.mode(), "embedded" if sched else "off")
    if s.staff_password == "change-me":
        log.warning("STAFF_PASSWORD is the default 'change-me'. Fine for local testing only.")
    yield
    if sched:
        sched.shutdown(wait=False)
    close_pool()


app = FastAPI(title="ClinicFlow AI", version="0.1.0-local", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in get_settings().cors_origins.split(",") if o.strip()],
                   allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"], allow_headers=["Content-Type", "Authorization", "X-Session-Token"])

@app.middleware("http")
async def fresh_reference_data(request: Request, call_next):
    """Any staff change (price, approval, setting...) is visible to patients immediately: drop the reference cache."""
    response = await call_next(request)
    if request.method != "GET" and not request.url.path.startswith(("/api/chat", "/api/public", "/api/auth")):
        clear_ref_cache()
    return response


@app.exception_handler(psycopg.OperationalError)
@app.exception_handler(psycopg_pool.PoolTimeout)
async def db_unavailable(request: Request, exc: Exception):
    log.error("database unavailable: %s", type(exc).__name__)   # no query text / patient data in logs
    return JSONResponse(status_code=503, content={"detail": "The clinic system is temporarily unavailable. Please try again in a moment or call the clinic."})


@app.exception_handler(Exception)
async def unexpected(request: Request, exc: Exception):
    log.exception("unhandled error on %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Something went wrong on our side. Please try again."})


app.include_router(chat.router)
app.include_router(public.router)
app.include_router(auth.router)
app.include_router(staff.router)
app.include_router(inbox.router)
app.include_router(whatsapp.router)
app.include_router(admin.router)


@app.get("/api/health")
def health():
    with conn() as c:
        fetch_one(c, "select 1 as ok")
    return {"status": "ok", "database": "ok", "llm_mode": llm.mode(), "timezone": get_settings().timezone}
