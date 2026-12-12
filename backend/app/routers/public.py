"""PUBLIC, read-only clinic information. No session needed, no patient data, only approved rows."""
from datetime import date, timedelta
import uuid

from fastapi import APIRouter, Query, Request

from .. import session_auth as sa
from ..config import get_settings
from ..db import conn, fetch_all, fetch_one, today_local
from ..services import retrieval
from ..services.clinic import confirmed_setting, setting
from ..services.slots import calendar_status, get_day_slots, open_dates

router = APIRouter(prefix="/api/public", tags=["public (no patient data)"])


def _limit(request: Request):
    sa.rate_limit(f"pub:{sa.client_ip(request)}", get_settings().rate_limit_ip_per_minute * 2, 60)


@router.get("/menu")
def menu(request: Request):
    _limit(request)
    with conn() as c:
        return {"categories": [{"id": str(x["id"]), "name": x["name"]} for x in retrieval.menu_categories(c)]}


@router.get("/clinic")
def clinic(request: Request):
    _limit(request)
    with conn() as c:
        return {"name": setting(c, "clinic_name", "The clinic"), "address": setting(c, "address", ""),
                "hours": confirmed_setting(c, "opening_hours_text")}


@router.get("/doctors")
def doctors(request: Request):
    _limit(request)
    with conn() as c:
        return [{"id": str(d["id"]), "name": d["name"]} for d in fetch_all(c, "select id, name from doctors where is_active order by created_at")]


@router.get("/open-dates")
def open_days(request: Request, days: int = Query(default=60, ge=1, le=120)):
    """Days the clinic works (for the calendar). Does not reveal anything about bookings."""
    _limit(request)
    with conn() as c:
        ids = [d["id"] for d in fetch_all(c, "select id from doctors where is_active")]
        horizon = min(days, int(setting(c, "max_booking_days_ahead", 60) or 60))
        t = today_local()
        return {"dates": [d.isoformat() for d in open_dates(c, ids, t, t + timedelta(days=horizon))]}


@router.get("/calendar")
def calendar(request: Request, days: int = Query(default=60, ge=1, le=120), treatment_id: uuid.UUID | None = None):
    """Working days with their state: 'open' (has free times) or 'full' (every time already booked, shown red).
    Reveals only whether a day is full, never who booked."""
    _limit(request)
    with conn() as c:
        ids = [d["id"] for d in fetch_all(c, "select id from doctors where is_active")]
        horizon = min(days, int(setting(c, "max_booking_days_ahead", 60) or 60))
        t = today_local()
        st = calendar_status(c, ids, t, t + timedelta(days=horizon), _duration(c, treatment_id))
        return {"days": st, "dates": [d for d, v in st.items() if v == "open"]}


def _duration(c, treatment_id):
    if not treatment_id:
        return None
    r = fetch_one(c, "select default_duration_minutes d from treatments where id=%s", (treatment_id,))
    return r["d"] if r else None


@router.get("/slots")
def slots(request: Request, day: date, treatment_id: uuid.UUID | None = None):
    """Start times for one day. `slots` = free times only (unchanged contract); `all` = every time with
    booked=true for taken ones (shown red). Only times, never who booked them."""
    _limit(request)
    with conn() as c:
        if day < today_local() or day > today_local() + timedelta(days=int(setting(c, "max_booking_days_ahead", 60) or 60)):
            return {"date": day.isoformat(), "slots": [], "all": []}
        dur = _duration(c, treatment_id)
        grid = {}
        for d in fetch_all(c, "select id, name from doctors where is_active order by created_at"):
            for s in get_day_slots(c, d["id"], day, dur):
                if s["status"] == "past":
                    continue
                cur = grid.get(s["start"])
                item = {"doctor_id": str(d["id"]), "doctor": d["name"], "start": s["start"], "end": s["end"], "booked": s["status"] != "free"}
                if cur is None or (cur["booked"] and not item["booked"]):    # a time is free if ANY doctor is free then
                    grid[s["start"]] = item
        allv = sorted(grid.values(), key=lambda x: x["start"])
        return {"date": day.isoformat(), "slots": [x for x in allv if not x["booked"]], "all": allv}
