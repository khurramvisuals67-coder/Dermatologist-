"""Roman Urdu concern words + wrinkle treatments from the doctor voice note (idempotent). Run from backend/: python scripts/add_roman_urdu.py"""
import os, sys
from pathlib import Path
os.chdir(Path(__file__).resolve().parents[1])
import psycopg
from app.config import get_settings

ALIASES = {
    "acne_scars": ["daagh", "dhabbe", "dhabba", "dhabay", "nishanat", "chehre ke nishan", "gaddhe", "gadhe", "pitted"],
    "melasma_pigmentation": ["jhayyan", "jhaiyon", "kala pan", "kalapan", "rang kala", "chehre ka rang", "pigment", "jhaaiyan", "kaale dhabbe"],
    "hair_fall": ["baal girna", "balon ka girna", "baal bohat gir", "baal gir rahe", "baal jhad", "baal tootna", "baal toot", "baal kamzor", "ganjapan", "gunjapan", "balon ka jhadna"],
    "wrinkles": ["jhuriyan", "jhurriyan", "jhuriyaan", "jhurian", "jhurrian", "jhurriyaan", "lakeer", "lakeeren", "budhapa", "buRhapa"],
    "unwanted_hair": ["baal khatam", "baal hatane", "baal hatwane", "baal saaf", "faltu baal", "zaid baal", "chehre ke baal", "badan ke baal", "laser se baal", "baal ki laser"],
}
WRINKLE_TREATMENTS = ["Botox (Korean)", "Gouri - Liquid Face Lift", "Mono Threads", "Long Threads", "CO2 Fractional Laser"]
with psycopg.connect(get_settings().database_url, prepare_threshold=None) as c:
    for slug, extra in ALIASES.items():
        cur = c.execute("select aliases from concerns where slug=%s", (slug,)).fetchone()[0]
        merged = cur + [a.lower() for a in extra if a.lower() not in {x.lower() for x in cur}]
        c.execute("update concerns set aliases=%s where slug=%s", (merged, slug))
    cid = c.execute("select id from concerns where slug='wrinkles'").fetchone()[0]
    for name in WRINKLE_TREATMENTS:
        tid = c.execute("select id from treatments where name=%s", (name,)).fetchone()[0]
        c.execute("""insert into treatment_concerns (treatment_id, concern_id, variant_names, source_reference, review_status)
                     values (%s,%s,null,'Doctor voice note: Wrinkles.ogg','approved') on conflict (treatment_id, concern_id) do nothing""", (tid, cid))
    c.commit()
    print(c.execute("select count(*) from treatment_concerns where concern_id=%s", (cid,)).fetchone()[0], "wrinkle treatments linked")
