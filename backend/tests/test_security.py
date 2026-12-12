import pytest
from app.db import conn, fetch_all
from app.main import app

PUBLIC_PREFIXES = ("/api/chat", "/api/public", "/api/auth/login", "/api/health", "/docs", "/openapi", "/redoc")


def staff_routes():
    out = []
    for path, ops in app.openapi()["paths"].items():
        if path.startswith("/api") and not path.startswith(PUBLIC_PREFIXES):
            out += [(m.upper(), path) for m in ops]
    return out


def test_found_staff_routes():
    assert len(staff_routes()) >= 35


@pytest.mark.parametrize("method,path", staff_routes())
def test_every_staff_route_rejects_anonymous_and_bad_tokens(client, method, path):
    import re
    url = re.sub(r"\{[^}]+\}", "00000000-0000-0000-0000-000000000000", path)
    for headers in ({}, {"Authorization": "Bearer nope"}, {"Authorization": "Basic abc"}):
        r = client.request(method, url, headers=headers, json={} if method != "GET" else None)
        assert r.status_code == 401, (method, path, r.status_code)


def test_login_rejects_wrong_credentials(client):
    assert client.post("/api/auth/login", json={"username": "doctor", "password": "wrong"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "x", "password": "change-me"}).status_code == 401


def test_rls_enabled_on_every_table():
    with conn() as c:
        rows = fetch_all(c, "select relname, relrowsecurity from pg_class where relnamespace='public'::regnamespace and relkind='r'")
    assert len(rows) >= 19
    assert [r["relname"] for r in rows if not r["relrowsecurity"]] == []


def test_no_policies_means_browser_roles_see_nothing():
    with conn() as c:
        assert fetch_all(c, "select 1 from pg_policies where schemaname='public'") == []


def test_chat_api_exposes_no_staff_data(client, chat):
    for path in ("/api/patients", "/api/appointments", "/api/notifications", "/api/dashboard/summary"):
        assert client.get(path).status_code == 401
    msgs = client.get(f"/api/chat/sessions/{chat.sid}/messages", headers=chat.h).json()
    assert isinstance(msgs, list)


def test_sql_injection_attempts_are_harmless(client, staff, chat):
    r = chat.say("'; drop table patients; --")
    assert r["reply"]
    assert client.get("/api/patients?q=%27%3B%20drop%20table%20patients%3B--", headers=staff).status_code == 200
    assert client.get("/api/appointments?q=%27%20or%201%3D1--", headers=staff).status_code == 200
    with conn() as c:
        assert c.execute("select count(*) n from patients").fetchone()["n"] > 0


def test_input_validation_on_staff_api(client, staff, doctor_id):
    assert client.post("/api/patients", headers=staff, json={"full_name": "A", "phone": "abc"}).status_code == 422
    assert client.put(f"/api/doctors/{doctor_id}/schedules/9", headers=staff, json={"start_time": "10:00", "end_time": "11:00", "slot_duration_minutes": 30}).status_code == 422
    assert client.put(f"/api/doctors/{doctor_id}/schedules/1", headers=staff, json={"start_time": "12:00", "end_time": "11:00", "slot_duration_minutes": 30}).status_code == 422
    assert client.put("/api/settings/confirmation_mode", headers=staff, json={"value": "whatever"}).status_code == 422
    assert client.get("/api/appointments?doctor_id=not-a-uuid", headers=staff).status_code == 422


def test_unapproved_content_is_never_served_to_patients(client, chat):
    with conn() as c:
        bad = [r["answer"] for r in fetch_all(c, "select answer from treatment_information where review_status <> 'approved'")]
    assert bad, "seed should contain needs_review poster content"
    for q in ["tell me about PRP", "melasma treatment", "acne scars", "scalp exosomes", "how many sessions for acne scars"]:
        reply = chat.say(q)["reply"]
        assert not any(b[:60] in reply for b in bad), q


def test_database_outage_returns_clean_503(client, chat, monkeypatch, staff):
    import psycopg
    from app.routers import chat as chat_router, staff as staff_router

    class Down:
        def __enter__(self): raise psycopg.OperationalError("connection to server at 10.0.0.1 failed: password=secret")
        def __exit__(self, *a): return False
    monkeypatch.setattr(chat_router, "conn", lambda: Down())
    monkeypatch.setattr(staff_router, "conn", lambda: Down())
    r = client.post("/api/chat/message", json={"session_id": chat.sid, "message": "hello"})
    assert r.status_code == 503 and "secret" not in r.text and "10.0.0.1" not in r.text
    r = client.get("/api/patients", headers=staff)
    assert r.status_code == 503 and "secret" not in r.text
