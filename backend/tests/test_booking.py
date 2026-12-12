import datetime as dt
import threading
from tests.conftest import make_patient, next_open_day, TEST_PHONE_PREFIX


def book(client, staff, doctor_id, patient, day, start, **kw):
    return client.post("/api/appointments", headers=staff, json={"patient_id": patient["id"], "doctor_id": doctor_id, "date": str(day), "start": start, **kw})


def test_slots_respect_schedule_break_and_notice(client, staff, doctor_id):
    day, slots = next_open_day(client, staff, doctor_id)
    starts = [s["start"] for s in slots]
    assert starts[0] >= "10:00" and "13:00" not in starts and "13:30" not in starts  # lunch break 13:00-14:00 (test values)
    assert all(s["end"] > s["start"] for s in slots)
    # past dates never offered
    assert client.get(f"/api/slots?doctor_id={doctor_id}&date={dt.date.today() - dt.timedelta(days=1)}", headers=staff).json() == []


def test_closed_day_has_no_slots(client, staff, doctor_id):
    d = dt.date.today() + dt.timedelta(days=1)
    while d.weekday() != 6:   # Sunday is closed in the seeded TEST schedule
        d += dt.timedelta(days=1)
    assert client.get(f"/api/slots?doctor_id={doctor_id}&date={d}", headers=staff).json() == []


def test_booked_slot_disappears_and_double_booking_is_rejected(client, staff, doctor_id):
    day, slots = next_open_day(client, staff, doctor_id)
    p1, p2 = make_patient(client, staff), make_patient(client, staff)
    assert book(client, staff, doctor_id, p1, day, slots[0]["start"]).status_code == 201
    after = [s["start"] for s in client.get(f"/api/slots?doctor_id={doctor_id}&date={day}", headers=staff).json()]
    assert slots[0]["start"] not in after
    r = book(client, staff, doctor_id, p2, day, slots[0]["start"])
    assert r.status_code == 409


def test_concurrent_booking_has_exactly_one_winner(client, staff, doctor_id):
    day, slots = next_open_day(client, staff, doctor_id)
    patients = [make_patient(client, staff, f"Racer {i}") for i in range(6)]
    codes = []
    def go(p):
        codes.append(book(client, staff, doctor_id, p, day, slots[1]["start"]).status_code)
    ts = [threading.Thread(target=go, args=(p,)) for p in patients]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert sorted(codes).count(201) == 1 and codes.count(409) == 5


def test_cancel_frees_the_slot_and_reschedule_moves_it(client, staff, doctor_id):
    day, slots = next_open_day(client, staff, doctor_id)
    p = make_patient(client, staff)
    a = book(client, staff, doctor_id, p, day, slots[0]["start"]).json()
    r = client.patch(f"/api/appointments/{a['id']}", headers=staff, json={"date": str(day), "start": slots[2]["start"]})
    assert r.status_code == 200 and r.json()["start_time"].startswith(slots[2]["start"])
    free = [s["start"] for s in client.get(f"/api/slots?doctor_id={doctor_id}&date={day}", headers=staff).json()]
    assert slots[0]["start"] in free and slots[2]["start"] not in free
    r = client.patch(f"/api/appointments/{a['id']}", headers=staff, json={"status": "cancelled", "reason": "pytest"})
    assert r.json()["status"] == "cancelled"
    free = [s["start"] for s in client.get(f"/api/slots?doctor_id={doctor_id}&date={day}", headers=staff).json()]
    assert slots[2]["start"] in free
    kinds = {n["notification_type"] for n in client.get("/api/notifications", headers=staff).json() if p["id"] == n["patient_id"]}
    assert {"appointment_cancelled", "appointment_rescheduled"} <= kinds


def test_reschedule_into_taken_slot_is_rejected(client, staff, doctor_id):
    day, slots = next_open_day(client, staff, doctor_id)
    p1, p2 = make_patient(client, staff), make_patient(client, staff)
    book(client, staff, doctor_id, p1, day, slots[0]["start"])
    b = book(client, staff, doctor_id, p2, day, slots[1]["start"]).json()
    r = client.patch(f"/api/appointments/{b['id']}", headers=staff, json={"date": str(day), "start": slots[0]["start"]})
    assert r.status_code == 409


def test_doctor_leave_removes_slots(client, staff, doctor_id):
    day, slots = next_open_day(client, staff, doctor_id, 5)
    r = client.post(f"/api/doctors/{doctor_id}/exceptions", headers=staff, json={"exception_date": str(day), "exception_type": "leave", "note": "pytest leave"})
    assert r.status_code == 201
    assert client.get(f"/api/slots?doctor_id={doctor_id}&date={day}", headers=staff).json() == []
    client.delete(f"/api/exceptions/{r.json()['id']}", headers=staff)
    assert client.get(f"/api/slots?doctor_id={doctor_id}&date={day}", headers=staff).json()


def test_status_transitions_and_validation(client, staff, doctor_id):
    day, slots = next_open_day(client, staff, doctor_id)
    p = make_patient(client, staff)
    a = book(client, staff, doctor_id, p, day, slots[0]["start"], status="pending_approval").json()
    assert client.patch(f"/api/appointments/{a['id']}", headers=staff, json={"status": "confirmed"}).json()["status"] == "confirmed"
    assert client.patch(f"/api/appointments/{a['id']}", headers=staff, json={"status": "banana"}).status_code in (409, 422)
    assert client.patch(f"/api/appointments/{a['id']}", headers=staff, json={"date": str(day)}).status_code == 422
    assert client.post("/api/appointments", headers=staff, json={"full_name": "X", "phone": "123", "doctor_id": doctor_id, "date": str(day), "start": "10:00"}).status_code == 422


def test_duplicate_phone_is_not_duplicated(client, staff):
    p = make_patient(client, staff, phone=f"{TEST_PHONE_PREFIX}5550001")
    r = client.post("/api/patients", headers=staff, json={"full_name": "Dup", "phone": "0399 555 0001", "patient_type": "new"})
    assert r.status_code == 409
