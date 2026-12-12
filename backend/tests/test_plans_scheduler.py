import datetime as dt
from app.db import conn, fetch_all
from tests.conftest import make_patient


def treatment(client, staff, name="PRP"):
    return next(t for t in client.get("/api/treatments", headers=staff).json() if t["name"] == name)


def plan(client, staff, p, **kw):
    body = {"patient_id": p["id"], "treatment_id": treatment(client, staff)["id"], "start_date": str(dt.date.today() - dt.timedelta(days=30))} | kw
    r = client.post("/api/treatment-plans", headers=staff, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_six_month_plan_with_doctor_entered_frequency_and_dates(client, staff):
    p = make_patient(client, staff)
    start = dt.date.today()
    r = plan(client, staff, p, start_date=str(start), end_date=str(start + dt.timedelta(days=182)), planned_sessions=6,
             frequency_description="once a month (doctor entered)", next_followup_date=str(start + dt.timedelta(days=30)))
    assert r["planned_sessions"] == 6 and r["completed_sessions"] == 0 and r["remaining_sessions"] == 6
    assert r["frequency_description"] == "once a month (doctor entered)"
    # shows up in the "long / multi-session plans" KPI
    assert client.get("/api/dashboard/summary", headers=staff).json()["patients_in_multi_session_plans"] >= 1


def test_completed_vs_remaining_sessions(client, staff):
    p = make_patient(client, staff)
    r = plan(client, staff, p, planned_sessions=6)
    for n in (1, 2):
        r = client.post(f"/api/treatment-plans/{r['id']}/sessions", headers=staff, json={"session_number": n, "status": "completed"}).json()
    assert (r["completed_sessions"], r["remaining_sessions"]) == (2, 4)
    r = client.post(f"/api/treatment-plans/{r['id']}/sessions", headers=staff, json={"session_number": 2, "status": "completed"}).json()
    assert r["completed_sessions"] == 2                      # idempotent
    r = client.post(f"/api/treatment-plans/{r['id']}/sessions", headers=staff, json={"session_number": 2, "status": "planned"}).json()
    assert (r["completed_sessions"], r["remaining_sessions"]) == (1, 5)   # corrections recalc, never negative
    assert client.post(f"/api/treatment-plans/{r['id']}/sessions", headers=staff, json={"session_number": 1, "status": "nonsense"}).status_code == 422


def test_next_followup_date_is_never_guessed(client, staff):
    p = make_patient(client, staff)
    r = plan(client, staff, p, planned_sessions=3)
    assert r["next_followup_date"] is None
    r = client.post(f"/api/treatment-plans/{r['id']}/sessions", headers=staff, json={"session_number": 1, "status": "completed"}).json()
    assert r["next_followup_date"] is None                   # completing a session does not invent a date
    d = str(dt.date.today() + dt.timedelta(days=21))
    r = client.post(f"/api/treatment-plans/{r['id']}/sessions", headers=staff, json={"session_number": 2, "status": "completed", "next_followup_date": d}).json()
    assert r["next_followup_date"] == d


def test_plan_date_validation(client, staff):
    p = make_patient(client, staff)
    r = client.post("/api/treatment-plans", headers=staff, json={"patient_id": p["id"], "treatment_id": treatment(client, staff)["id"], "start_date": "2026-05-01", "end_date": "2026-04-01"})
    assert r.status_code == 422


def _counts(client, staff):
    return client.post("/api/admin/run-scheduler", headers=staff).json()


def test_scheduler_creates_followup_notifications_once(client, staff):
    p = make_patient(client, staff, "Pytest Overdue")
    today = dt.date.today()
    plan(client, staff, p, planned_sessions=4, next_followup_date=str(today - dt.timedelta(days=4)))
    first = _counts(client, staff)
    assert first["followup_overdue"] >= 1
    mine = [n for n in client.get("/api/notifications", headers=staff).json() if n["patient_id"] == p["id"]]
    assert len(mine) == 1 and mine[0]["notification_type"] == "followup_overdue"
    for _ in range(3):
        again = _counts(client, staff)
        assert again["followup_overdue"] == 0 and again["followup_due"] == 0
    mine = [n for n in client.get("/api/notifications", headers=staff).json() if n["patient_id"] == p["id"]]
    assert len(mine) == 1                                   # duplicate runs create no duplicates


def test_scheduler_due_soon_and_ignores_plans_without_dates_or_inactive(client, staff):
    today = dt.date.today()
    soon, nodate, paused = make_patient(client, staff), make_patient(client, staff), make_patient(client, staff)
    plan(client, staff, soon, next_followup_date=str(today + dt.timedelta(days=2)))
    plan(client, staff, nodate)
    pl = plan(client, staff, paused, next_followup_date=str(today - dt.timedelta(days=9)))
    client.patch(f"/api/treatment-plans/{pl['id']}", headers=staff, json={"status": "paused"})
    _counts(client, staff)
    notes = client.get("/api/notifications", headers=staff).json()
    got = lambda p: [n for n in notes if n["patient_id"] == p["id"]]
    assert [n["notification_type"] for n in got(soon)] == ["followup_due"]
    assert got(nodate) == [] and got(paused) == []


def test_upcoming_appointment_notification_once(client, staff, doctor_id):
    from tests.conftest import next_open_day
    day, slots = next_open_day(client, staff, doctor_id, 1)
    p = make_patient(client, staff)
    client.post("/api/appointments", headers=staff, json={"patient_id": p["id"], "doctor_id": doctor_id, "date": str(day), "start": slots[0]["start"]})
    lead = (day - dt.date.today()).days
    client.put("/api/settings/appointment_reminder_lead_days", headers=staff, json={"value": lead, "is_confirmed": True})
    try:
        _counts(client, staff); _counts(client, staff)
        up = [n for n in client.get("/api/notifications", headers=staff).json() if n["patient_id"] == p["id"] and n["notification_type"] == "appointment_upcoming"]
        assert len(up) == 1
    finally:
        client.put("/api/settings/appointment_reminder_lead_days", headers=staff, json={"value": 1, "is_confirmed": False})


def test_notification_read_and_acknowledge(client, staff):
    r = client.post("/api/notifications", headers=staff, json={"type": "staff_task", "title": "pytest task", "message": "call patient"})
    nid = r.json()["id"]
    assert client.post(f"/api/notifications/{nid}/read", headers=staff).status_code == 200
    assert client.post(f"/api/notifications/{nid}/acknowledge", headers=staff).status_code == 200
    n = next(n for n in client.get("/api/notifications", headers=staff).json() if n["id"] == nid)
    assert n["is_read"] and n["acknowledged_at"]
    assert client.post("/api/notifications", headers=staff, json={"type": "followup_due", "title": "x", "message": "y"}).status_code == 422
    with conn() as c:
        c.execute("delete from notifications where title='pytest task'")


def test_kpis_come_from_database(client, staff, doctor_id):
    before = client.get("/api/dashboard/summary", headers=staff).json()
    make_patient(client, staff)
    after = client.get("/api/dashboard/summary", headers=staff).json()
    assert after["total_patients"] == before["total_patients"] + 1
    with conn() as c:
        n = c.execute("select count(*) n from patients").fetchone()["n"]
    assert after["total_patients"] == n


def test_analytics_shapes(client, staff):
    for g in ("day", "week", "month"):
        r = client.get(f"/api/analytics?granularity={g}", headers=staff)
        assert r.status_code == 200 and {"appointments_over_time", "top_treatments", "new_vs_returning", "followups"} <= set(r.json())
    assert client.get("/api/analytics?granularity=year", headers=staff).status_code == 422
