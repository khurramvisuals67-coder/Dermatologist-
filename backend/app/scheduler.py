"""Follow-up / reminder checks that create doctor-dashboard notifications.

* Reads due dates from Supabase (nothing important lives only in memory).
* Idempotent: every notification has a dedupe_key with a unique constraint, so running this
  every minute or twice in a row never creates duplicates.
* Never invents or moves a clinical schedule: it only reports dates the doctor already entered.

Run options (see README):
  - embedded: starts automatically with the API when SCHEDULER_ENABLED=true
  - dedicated worker:  python -m app.scheduler          (loops forever)
                       python -m app.scheduler --once   (single run, e.g. from cron)
"""
import argparse
import logging
import time
from datetime import date, datetime, time as dtime, timedelta

from .config import get_settings
from .db import close_pool, conn, fetch_all, init_pool, today_local
from .services.clinic import setting
from .services.notifications import create_notification

log = logging.getLogger("clinicflow.scheduler")


def run_checks(c, today: date | None = None) -> dict:
    today = today or today_local()
    tz = get_settings().tz
    lead = int(setting(c, "followup_lead_days", 3) or 0)
    alead = int(setting(c, "appointment_reminder_lead_days", 1) or 0)
    made = {"followup_due": 0, "followup_overdue": 0, "appointment_upcoming": 0}

    plans = fetch_all(
        c,
        """select p.id, p.patient_id, p.next_followup_date, p.completed_sessions, p.planned_sessions,
                  pt.full_name, t.name as treatment
           from treatment_plans p join patients pt on pt.id = p.patient_id join treatments t on t.id = p.treatment_id
           where p.status = 'active' and p.next_followup_date is not null and p.next_followup_date <= %s""",
        (today + timedelta(days=lead),),
    )
    for p in plans:
        nxt = p["next_followup_date"]
        done = c.execute("select count(*) n from treatment_sessions where treatment_plan_id=%s and status='completed'", (p["id"],)).fetchone()["n"]
        progress = f"{done} of {p['planned_sessions']} sessions completed" if p["planned_sessions"] else f"{done} sessions completed"
        due_at = datetime.combine(nxt, dtime(0, 0), tzinfo=tz)
        if nxt < today:
            nid = create_notification(
                c, ntype="followup_overdue", title="Follow-up overdue",
                message=f"{p['full_name']}: {p['treatment']} follow-up was due {nxt.isoformat()} ({(today - nxt).days} days ago). {progress}.",
                patient_id=p["patient_id"], plan_id=p["id"], due_at=due_at, dedupe_key=f"followup_overdue:{p['id']}:{nxt.isoformat()}")
            made["followup_overdue"] += 1 if nid else 0
        else:
            nid = create_notification(
                c, ntype="followup_due", title="Follow-up due soon",
                message=f"{p['full_name']}: {p['treatment']} follow-up is due {nxt.isoformat()}. {progress}.",
                patient_id=p["patient_id"], plan_id=p["id"], due_at=due_at, dedupe_key=f"followup_due:{p['id']}:{nxt.isoformat()}")
            made["followup_due"] += 1 if nid else 0

    appts = fetch_all(
        c,
        """select a.id, a.patient_id, a.appointment_date, a.start_time, pt.full_name
           from appointments a join patients pt on pt.id = a.patient_id
           where a.status = 'confirmed' and a.appointment_date = %s""",
        (today + timedelta(days=alead),),
    )
    for a in appts:
        nid = create_notification(
            c, ntype="appointment_upcoming", title="Upcoming appointment",
            message=f"{a['full_name']} at {a['start_time'].strftime('%H:%M')} on {a['appointment_date'].isoformat()}.",
            patient_id=a["patient_id"], appointment_id=a["id"], dedupe_key=f"appt_upcoming:{a['id']}:{a['appointment_date'].isoformat()}")
        made["appointment_upcoming"] += 1 if nid else 0
    return made


def job() -> dict:
    with conn() as c:
        # several API workers each run an embedded scheduler: only one may run the checks at a time
        if not c.execute("select pg_try_advisory_xact_lock(727001) as ok").fetchone()["ok"]:
            return {}
        made = run_checks(c)
    log.info("scheduler run: %s", made)
    return made


def start_background():
    """Embedded scheduler used by the API process."""
    from apscheduler.schedulers.background import BackgroundScheduler
    s = get_settings()
    sched = BackgroundScheduler(timezone=s.timezone)
    sched.add_job(job, "interval", minutes=s.scheduler_interval_minutes, id="followup_checks",
                  next_run_time=datetime.now(s.tz) + timedelta(seconds=5), max_instances=1, coalesce=True)
    if s.whatsapp_access_token and s.whatsapp_phone_number_id:
        from .services import whatsapp
        sched.add_job(whatsapp.flush_outbox, "interval", seconds=10, id="whatsapp_outbox", max_instances=1, coalesce=True)
    sched.start()
    return sched


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args()
    init_pool()
    try:
        if args.once:
            print(job())
        else:
            interval = get_settings().scheduler_interval_minutes * 60
            while True:
                try:
                    job()
                except Exception:
                    log.exception("scheduler run failed")
                time.sleep(interval)
    finally:
        close_pool()
