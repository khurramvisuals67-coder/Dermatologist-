"""Load the clinic's own material into the database (idempotent, safe to re-run).

  1. Procedure / session details from the doctor's voice notes (dermatologist/*.ogg, transcribed to
     docs/voice_note_transcripts/) -> treatment_information, approved (it is the doctor's own explanation).
  2. Approves the poster descriptions (the clinic's own posters).
  3. confirmation_mode = auto_confirm (clinic decision: bookings are confirmed instantly, no approval step).
  4. --patients : REMOVES every patient, appointment, plan, notification and chat, then loads the real patients
     from scripts/_register_private.py (private, not in git). Prices are NOT taken from the
     voice notes: the price list stays the only price source.

    python scripts/load_clinic_data.py              # 1-3
    python scripts/load_clinic_data.py --patients   # 1-4
"""
import sys
import uuid
from pathlib import Path as _P
sys.path.insert(0, str(_P(__file__).resolve().parents[1]))

import psycopg

from app.config import get_settings
from app.services.clinic import normalize_phone

NS = uuid.UUID("6f1c2a52-5d0e-4c1a-9a43-0c1e2b7d9a10")
T = {  # treatment ids (stable, from the generated seed)
    "laser_hair": "ed641dbc-a0ec-5dee-bc15-0e8656649090", "scarlet": "8887a91f-2e80-5539-9a7a-bf3f6127a571",
    "co2": "1ae7f561-ae97-53e7-8ece-88feb03d6180", "botox": "b5fa79df-8a64-5ec1-983a-a2b88e1a86ad",
    "microneedling": "6e256665-e274-5823-9d55-95f5464a5333", "prp": "afe0d48e-233c-5616-ac3f-1fb0342d6c7c",
    "stem": "3c3b796d-def3-5103-8194-61e3ae0ad40d", "cocktail": "637c910d-7596-5a99-8aa7-1331a73409df",
    "pdrn": "04e74212-e6f7-56f4-bf9a-d7964f5b8e63", "pn": "b52c3bb1-eb8e-544c-b0ce-e83c0e05e2ee",
    "exo_kr": "466a9dc2-53ea-5e3d-b80f-c3e944001225", "exo_res": "b05e794f-acc1-5924-bb35-565044dbdf2f",
    "exo_inv": "30d6f420-4751-5b19-9ff8-6c665aee2dc5", "exo_vex": "60490792-7265-56cf-b40e-2c2a7c14587d",
    "subcision": "6dd0b646-0d94-5364-ac94-ac27a70e0a88", "mono": "73bca137-28e0-515a-9505-5769f97d2927",
    "long": "82397d55-08e7-5bee-a971-f133f94cf0d7", "gouri": "159774b5-6d39-5d77-8313-c662fd056fc0",
    "transplant": "23156499-8ce7-5338-a420-c2f916a89729",
}

ACNE = ("For acne scars the clinic's protocol is subcision together with microneedling and PRP, RF microneedling and CO2 laser. "
        "Subcision usually needs 2 to 3 sessions; RF microneedling and CO2 usually one session each. "
        "Clearing the skin takes about 3 to 4 months in total.")
ACNE_ACTIVE = ("If there is also active acne, the doctor first controls it with medication (this takes about 2 to 3 months) "
               "before the scar treatment starts.")
HAIR = ("For hair fall the clinic offers PRP, hair cocktail, exosomes and stem cells, and a hair transplant in advanced cases. "
        "Which one is suitable is decided at the consultation.")
HAIR_ROOT = ("The doctor arranges blood tests to find the root cause of the hair fall and gives proper medication alongside the treatment.")
HAIR_SESS = "Exosome or hair-cocktail treatment is usually 2 to 3 sessions, depending on the type of hair fall."
MELASMA = ("For melasma the clinic offers PDRN, glow cocktail and polynucleotides. The doctor assesses your skin before injecting "
           "and switches treatments depending on what suits you, along with skin-care advice.")
MELASMA_SESS = ("Usually 2 to 3 sessions are needed (up to 4, depending on skin type). In the doctor's experience many patients see "
                "about 50 to 60 percent improvement after 2 to 3 sessions.")
INFO = [  # (key, treatment, type, text, voice note)
    ("lhr1", "laser_hair", "session_guidance", "Laser hair removal usually takes 8 to 10 sessions. The second session is 21 days after the first, then one session every month.", "Laser hair removal.ogg"),
    ("lhr2", "laser_hair", "aftercare", "The treated hair starts to shed 7 to 8 days after a session, and most of it has shed by about day 15.", "Laser hair removal.ogg"),
    ("lhr3", "laser_hair", "faq", "The price depends on the body part being treated.", "Laser hair removal.ogg"),
    ("lhr4", "laser_hair", "session_guidance", "After the regular course, a touch-up session is done about every 4 to 5 months.", "Laser hair removal.ogg"),
    ("acn1", "subcision", "description", ACNE, "Acne scars.ogg"), ("acn2", "subcision", "limitation", ACNE_ACTIVE, "Acne scars.ogg"),
    ("acn3", "scarlet", "description", ACNE, "Acne scars.ogg"), ("acn4", "scarlet", "limitation", ACNE_ACTIVE, "Acne scars.ogg"),
    ("acn5", "co2", "description", ACNE, "Acne scars.ogg"), ("acn6", "co2", "limitation", ACNE_ACTIVE, "Acne scars.ogg"),
    ("acn7", "microneedling", "description", ACNE, "Acne scars.ogg"),
    ("co2w", "co2", "faq", "CO2 laser is also one of the clinic's options for wrinkles.", "Wrinkles.ogg"),
    ("btx1", "botox", "description", "Botox is one of the clinic's treatments for wrinkles. The price varies from area to area.", "Wrinkles.ogg"),
    ("btx2", "botox", "session_guidance", "Results start to show around day 7, the full result is seen around day 14, and it lasts about 5 to 6 months.", "Wrinkles.ogg"),
    ("gou1", "gouri", "session_guidance", "Results of the liquid face lift (Gouri) start to show after about one and a half months and last about one and a half to two years.", "Wrinkles.ogg"),
    ("thr1", "mono", "preparation", "For a thread lift (including PCL threads) the clinic first needs your pictures, name and age; the doctor then plans the treatment and advises you.", "Wrinkles.ogg"),
    ("thr2", "long", "preparation", "For a thread lift (including PCL threads) the clinic first needs your pictures, name and age; the doctor then plans the treatment and advises you.", "Wrinkles.ogg"),
    ("mel1", "pdrn", "description", MELASMA, "Melasma.ogg"),
    ("mel2", "pdrn", "faq", "PDRN comes in three levels chosen by your skin's condition: Standard is PDRN only; Premium is PDRN with niacinamide; Gold is PDRN with growth factors, copper peptides, hyaluronic acid and glutathione.", "Melasma.ogg"),
    ("mel3", "pdrn", "session_guidance", MELASMA_SESS, "Melasma.ogg"),
    ("mel4", "pn", "description", MELASMA, "Melasma.ogg"), ("mel5", "pn", "faq", "Polynucleotides come in 1% and 2% strengths.", "Melasma.ogg"),
    ("mel6", "pn", "session_guidance", MELASMA_SESS, "Melasma.ogg"),
    ("mel7", "cocktail", "description", MELASMA, "Melasma.ogg"), ("mel8", "cocktail", "session_guidance", MELASMA_SESS, "Melasma.ogg"),
]
for _k in ("prp", "stem", "exo_kr", "exo_res", "exo_inv", "exo_vex", "transplant"):
    INFO += [(f"hair1{_k}", _k, "description", HAIR, "Hair fall.ogg"), (f"hair2{_k}", _k, "preparation", HAIR_ROOT, "Hair fall.ogg")]
    if _k != "transplant":
        INFO.append((f"hair3{_k}", _k, "session_guidance", HAIR_SESS, "Hair fall.ogg"))

# The real patient register lives in scripts/_register_private.py (git-ignored: it holds real names and phone numbers).
def _register():
    try:
        from _register_private import REGISTER
    except ImportError:
        sys.exit("scripts/_register_private.py is missing: it is kept private and is not in the repository.")
    return REGISTER


def load_info(c):
    c.execute("delete from treatment_information where source_type='clinic_voice_note'")
    for key, tk, typ, text, src in INFO:
        c.execute("""insert into treatment_information (id, treatment_id, information_type, answer, source_type, source_reference,
                     review_status, approved_by) values (%s,%s,%s,%s,'clinic_voice_note',%s,'approved','Doctor voice note')""",
                  (str(uuid.uuid5(NS, key)), T[tk], typ, text, f"Voice note: {src}"))
    n = c.execute("update treatment_information set review_status='approved', approved_by='Clinic poster' "
                  "where source_type='poster' and review_status='needs_review'").rowcount
    print(f"voice-note info rows: {len(INFO)}; poster rows approved: {n}")


def set_auto_confirm(c):
    c.execute("""insert into clinic_settings (key, value, is_confirmed, note) values ('confirmation_mode', '"auto_confirm"', true,
                 'Clinic decision: bookings are confirmed instantly (no approval step).')
                 on conflict (key) do update set value=excluded.value, is_confirmed=true, note=excluded.note""")
    n = c.execute("update appointments set status='confirmed' where status in ('requested','pending_approval')").rowcount
    print(f"confirmation_mode=auto_confirm; {n} waiting requests confirmed")


def load_patients(c):
    for tbl in ("notifications", "treatment_sessions", "treatment_plans", "appointments", "chat_messages", "chat_sessions", "patients"):
        print(f"deleted {c.execute(f'delete from {tbl}').rowcount} rows from {tbl}")
    by_phone: dict[str, dict] = {}
    no_phone = []
    REGISTER = _register()
    for sr, name, raw, proc in REGISTER:
        key = normalize_phone(raw) or (("0" + raw) if raw and not raw.startswith("0") else raw)
        if not key:
            no_phone.append((sr, name, proc))
            continue
        e = by_phone.setdefault(key, {"names": [], "lines": [], "raw": raw, "valid": bool(normalize_phone(raw))})
        e["names"].append(name)
        e["lines"].append(f"#{sr} {name}: {proc}")
    for sr, name, proc in no_phone:     # e.g. second 'Noreen' row without a number: note it on the patient of the same name
        tgt = next((e for e in by_phone.values() if name in e["names"]), None)
        if tgt:
            tgt["lines"].append(f"#{sr} {name} (no number written): {proc}")
    for key, e in by_phone.items():
        note = "From the daily patient register (Saturday, photo of 24 Nov 2026). " + "; ".join(e["lines"]) + "."
        if len(set(e["names"])) > 1:
            note += f" Same phone number used by: {', '.join(e['names'])}."
        if not e["valid"]:
            note += f" CHECK NUMBER: register shows '{e['raw']}' (too few digits)."
        c.execute("insert into patients (full_name, phone, phone_normalized, patient_type, notes) values (%s,%s,%s,'existing',%s)",
                  (e["names"][0], key, key, note))
    print(f"loaded {len(by_phone)} patients from {len(REGISTER)} register rows")


if __name__ == "__main__":
    with psycopg.connect(get_settings().database_url, prepare_threshold=None) as c:
        load_info(c)
        set_auto_confirm(c)
        if "--patients" in sys.argv:
            load_patients(c)
        c.commit()
    print("done")
