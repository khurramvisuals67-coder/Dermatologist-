import os, sys, uuid, datetime as dt
from pathlib import Path

# Tests run against a LOCAL/TEST database only. Never point DATABASE_URL at production data.
os.environ.setdefault("DATABASE_URL", "postgresql://postgres@/clinicflow_test?host=/tmp&port=5433")
os.environ["LLM_MODE"] = "mock"
os.environ["SCHEDULER_ENABLED"] = "false"
os.environ.setdefault("STAFF_PASSWORD", "change-me")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from fastapi.testclient import TestClient

from app.db import conn, fetch_all, fetch_one
from app.main import app

TEST_PHONE_PREFIX = "0399"   # every row created by tests uses this prefix and is deleted afterwards


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def staff(client):
    r = client.post("/api/auth/login", json={"username": "doctor", "password": os.environ["STAFF_PASSWORD"]})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="session")
def doctor_id(client, staff):
    return client.get("/api/doctors", headers=staff).json()[0]["id"]


@pytest.fixture(autouse=True)
def cleanup():
    from app.session_auth import reset_rate_limits
    reset_rate_limits()
    yield
    with conn() as c:
        ids = [r["id"] for r in fetch_all(c, "select id from patients where phone_normalized like %s", (TEST_PHONE_PREFIX + "%",))]
        if ids:
            for tbl in ("notifications", "appointments", "treatment_plans"):
                c.execute(f"delete from {tbl} where patient_id = any(%s)", (ids,))
            c.execute("update chat_sessions set verified_patient_id=null where verified_patient_id = any(%s)", (ids,))
            c.execute("delete from patients where id = any(%s)", (ids,))
        c.execute("delete from schedule_exceptions where note like 'pytest%%'")


def next_open_day(client, staff, doctor_id, start_offset=2):
    """First future date that actually has free slots (skips closed days)."""
    d = dt.date.today() + dt.timedelta(days=start_offset)
    for _ in range(14):
        s = client.get(f"/api/slots?doctor_id={doctor_id}&date={d}", headers=staff).json()
        if s:
            return d, s
        d += dt.timedelta(days=1)
    raise AssertionError("no open day found in 14 days")


class Chat:
    def __init__(self, client):
        self.c = client
        j = client.post("/api/chat/sessions").json()
        self.sid, self.token = j["session_id"], j["token"]
        self.h = {"X-Session-Token": self.token}

    def say(self, text):
        r = self.c.post("/api/chat/message", json={"session_id": self.sid, "message": text}, headers=self.h)
        assert r.status_code == 200, r.text
        return r.json()

    def verify(self, phone, code="123456"):
        return self.c.post("/api/chat/verify", json={"session_id": self.sid, "phone": phone, "code": code}, headers=self.h)


@pytest.fixture
def chat(client):
    return Chat(client)


def make_patient(client, staff, name="Pytest Patient", phone=None):
    phone = phone or f"{TEST_PHONE_PREFIX}{uuid.uuid4().int % 10**7:07d}"
    r = client.post("/api/patients", headers=staff, json={"full_name": name, "phone": phone, "patient_type": "existing"})
    assert r.status_code == 201, r.text
    return r.json()


def blob(r):
    """Everything a patient can read in one bot reply: text + price cards."""
    parts = [r["reply"]]
    for c in r.get("cards") or []:
        parts.append(c["treatment"])
        parts += [f"{i['variant']} {i['price']}" for i in c["items"]]
    return "\n".join(parts)
