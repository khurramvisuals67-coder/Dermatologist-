"""Regression tests for the conversation problems reported while using the chat."""
import datetime as dt
import re
from tests.conftest import blob, next_open_day, TEST_PHONE_PREFIX


def test_follow_up_uses_previous_treatment_and_typos(chat):
    chat.say("do u have botox?")
    r = chat.say("what is the price of forhead")                 # typo + no treatment name
    assert "35,000" in r["reply"] and "Botox" in r["reply"]
    assert not r["cards"]                                        # one answer, no repeated list


def test_procedure_question_never_uses_model_knowledge(chat):
    chat.say("do u have botox?")
    r = chat.say("whats the procedure of forehead botox?")
    t = r["reply"].lower()
    assert "doctor" in t and "won't guess" in t
    assert not re.search(r"needle|anesthetic|inject|swelling|redness", t)


def test_no_disclaimer_boilerplate_and_no_duplicate_lists(chat):
    r = chat.say("do u have botox?")
    assert "medical advice" not in r["reply"].lower() and "Rs." not in r["reply"]   # prices only in the card
    assert r["cards"] and r["cards"][0]["treatment"] == "Botox (Korean)"
    r = chat.say("tell me the price of weight loss?")
    assert r["reply"].count("200,000") == 1 and not r["cards"]


def test_public_calendar_and_slots_for_the_form(client, staff, doctor_id):
    cal = client.get("/api/public/open-dates").json()["dates"]
    assert cal and all(dt.date.fromisoformat(d) >= dt.date.today() for d in cal)
    assert all(dt.date.fromisoformat(d).weekday() != 6 for d in cal)            # Sundays closed in the test schedule
    day = dt.date.fromisoformat(cal[0])
    r = client.get(f"/api/public/slots?day={day}").json()
    assert r["slots"] and set(r["slots"][0]) == {"doctor_id", "doctor", "start", "end"}   # times only, no patient info
    assert client.get(f"/api/public/slots?day={dt.date.today() - dt.timedelta(days=1)}").json()["slots"] == []
