import re
import pytest
from app.db import conn, fetch_all
from tests.conftest import blob
from tests.expected_prices import EXPECTED, STARTING


def norm(s):
    return re.sub(r"[^a-z0-9.%+/]", "", s.lower())


@pytest.fixture(scope="module")
def db_prices():
    with conn() as c:
        return fetch_all(c, """select t.name tname, p.variant_name, p.price_pkr, p.price_type, p.review_status
                               from treatment_prices p join treatments t on t.id=p.treatment_id""")


def test_every_expected_price_is_in_database(db_prices):
    missing = []
    for tname, variant, price in EXPECTED:
        rows = [r for r in db_prices if r["tname"] == tname and norm(variant) in norm(r["variant_name"])]
        if not any(r["price_pkr"] == price for r in rows):
            missing.append((tname, variant, price, [(r["variant_name"], r["price_pkr"]) for r in rows]))
    assert not missing, f"{len(missing)} price mismatches: {missing[:5]}"


def test_full_price_list_loaded(db_prices):
    # The PDF has 125 priced rows; poster-only rows are extra and must not be 'approved'
    approved_pdf = [r for r in db_prices if r["review_status"] == "approved"]
    assert len(approved_pdf) >= 125
    assert {r["tname"] for r in db_prices} >= {"Laser Hair Removal", "Hydrafacial", "Exosomes (Korean)", "Hair Transplant"}


def test_poster_only_prices_are_not_approved(db_prices):
    for r in db_prices:
        if (r["tname"], r["variant_name"]) in {("PRP", "PRP"), ("Subcision", "Subcision")}:
            assert r["review_status"] == "needs_review"


def test_starting_and_conditional_types(db_prices):
    for tname, variant in STARTING:
        rows = [r for r in db_prices if r["tname"] == tname and norm(variant) in norm(r["variant_name"])]
        assert rows and all(r["price_type"] in ("starting_at", "depends_on_graft_count") for r in rows), (tname, variant)
    by = {(r["tname"], r["variant_name"]): r["price_type"] for r in db_prices}
    assert by[("Stem Cell", "Stem Cell")] == "depends_on_brand"
    assert by[("Chemical Peel", "Body peel (per part)")] == "depends_on_area"
    assert by[("Pico Q Switch", "Tattoo removal")] == "quote_required"


def test_chat_quotes_exact_prices(chat):
    r = chat.say("laser hair removal full legs price")
    assert "9,000" in r["reply"]
    r = chat.say("what is the price of upper lips laser")
    assert "1,500" in r["reply"]
    r = chat.say("Hydrafacial Oxygeno price")
    assert "12,000" in r["reply"]


def test_chat_describes_starting_and_conditional_prices(chat):
    assert "starting" in chat.say("lip filler price")["reply"].lower()
    r = chat.say("hair transplant price")["reply"].lower()
    assert "100,000" in r and ("graft" in r or "start" in r)
    assert "confirm" in chat.say("body peel price")["reply"].lower()
    assert "brand" in chat.say("stem cell price")["reply"].lower()


def test_poster_only_price_never_quoted(chat):
    reply = chat.say("how much is subcision")["reply"]
    assert "15,000" not in reply and "confirm" in reply.lower()


def test_unknown_treatment_does_not_invent_a_price(chat):
    r = chat.say("how much is the unicorn rejuvenation treatment")
    assert not re.search(r"Rs\.?\s*\d", r["reply"])
    assert not r["cards"]
    # a specific unknown name is not found; a vague one gets the clinic's own list. Neither invents a price.
    r2 = chat.say("price of xyzzy laser plus")
    assert not re.search(r"Rs\.?\s*\d", r2["reply"]) and ("confirm" in r2["reply"].lower() or "couldn't find" in r2["reply"].lower())


@pytest.mark.parametrize("msg,expect", [
    ("full legs laser ka rate kya hai", "9,000"),            # Roman Urdu
    ("لیزر ہیئر ریموول فل لیگز کی قیمت", "9,000"),            # Urdu script
    ("hydrafacial signature ki qeemat", "8,000"),
])
def test_multilingual_price_questions(chat, msg, expect):
    assert expect in blob(chat.say(msg))
