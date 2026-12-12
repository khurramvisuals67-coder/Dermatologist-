"""Generate supabase/seed/*.sql from the clinic price list (PDF text) plus poster content.

Run:  python backend/scripts/generate_seed.py

The price list is parsed directly from supabase/seed/source/price_list_extracted.txt (made with
`pdftotext -layout` from the supplied PDF) so no priced row can be skipped or mistyped. The script
fails loudly if the number of priced rows differs from what the PDF contains (125).

Nothing here is invented: unknown clinic facts (consultation fee, working hours, doctor name,
confirmation mode) are written as TEST values with is_confirmed = false, and every conflict or gap
is recorded in data_review_flags for the clinic to resolve.
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
from app.services.lang import norm_text_u
import re
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "supabase/seed/source/price_list_extracted.txt"
OUT_REF = ROOT / "supabase/seed/001_reference_data.sql"
OUT_DEMO = ROOT / "supabase/seed/002_demo_data.sql"
NS = uuid.UUID("6f1c2d3e-0000-4000-8000-00000000c11f")
EXPECTED_PRICED_ROWS = 125

PDF_REF = "Aftab_Afzal_Aesthetics_Price_List_Revised.pdf"
POSTER_MEL = "Poster: Melasma (WhatsApp Image 2026-11-15 12.13.46 PM)"
POSTER_ACNE = "Poster: Acne Scars (WhatsApp Image 2026-11-15 12.13.46 PM (1))"
POSTER_SCALP = "Poster: Scalp Exosomes (WhatsApp Image 2026-11-15 12.13.47 PM)"



# Extra search phrases (English body-part phrases, Roman Urdu, Urdu script). Aliases only help the chatbot FIND a
# treatment by name; they never create prices. Urdu spellings are written in the folded form used by lang.norm_text_u.
EXTRA_ALIASES = {
    "Laser Hair Removal": ["upper lips", "upper lip", "beard line", "beard", "bikini", "full legs", "half legs", "full arms", "half arm", "full body laser", "hair laser", "laser hair",
                           "لیزر ہیئر ریموول", "لیزر ہیئر ریمول", "ہیئر ریموول", "لیزر ہیئر", "لیزر ہیر ریموول", "ان چاہے بال", "غیر ضروری بال"],
    "Hydrafacial": ["ہائیڈرا فیشل", "ہائیڈرافیشل", "ہائیڈرا"],
    "Botox (Korean)": ["بوٹوکس", "بوٹاکس", "botox injection"],
    "Fillers": ["فلر", "فلرز", "لپ فلر", "چیک فلر", "ہونٹوں کا فلر"],
    "HIFU": ["ہائفو", "ہائیفو"],
    "PRP": ["پی آر پی", "پلازمہ"],
    "Chemical Peel": ["کیمیکل پیل", "پیل", "peeling"],
    "CO2 Fractional Laser": ["سی او ٹو لیزر", "فریکشنل لیزر", "co2 fractional"],
    "Carbon Laser": ["کاربن لیزر", "carbon facial"],
    "Pico Q Switch": ["پیکو لیزر", "ٹیٹو ریموول", "ٹیٹو"],
    "Exosomes (Korean)": ["ایکسوسومز", "ایگزوسومز", "ایکسوسوم", "کوریائی ایکسوسومز"],
    "Hair Transplant": ["ہیئر ٹرانسپلانٹ", "ہیر ٹرانسپلانٹ", "بالوں کی پیوند کاری", "hair transplantation"],
    "Microneedling": ["مائیکرو نیڈلنگ", "مائیکرونیڈلنگ", "micro needling"],
    "Scarlet Laser": ["سکارلٹ", "سکارلیٹ"],
    "Weight Loss Injections": ["وزن کم کرنے کے انجیکشن", "weight loss injection"],
    "Stem Cell": ["سٹیم سیل", "اسٹیم سیل"],
    "Long Threads": ["تھریڈز", "تھریڈ لفٹ"],
    "Mono Threads": ["مونو تھریڈ", "مونو تھریڈز"],
    "Glutathione Drip": ["گلوٹاتھیون", "گلوٹاتھائیون", "گلوٹاتھایون"],
    "PDRN": ["پی ڈی آر این"],
    "Polynucleotide": ["پولی نیوکلیوٹائیڈ"],
    "Booster Filler": ["بوسٹر", "اسکن بوسٹر", "سکن بوسٹر"],
    "Gouri - Liquid Face Lift": ["گوری"],
    "Melasma / Glow Cocktail": ["کاک ٹیل", "melasma cocktail"],
}


def uid(*parts):
    return str(uuid.uuid5(NS, "|".join(parts)))


def q(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    return "'" + str(v).replace("'", "''") + "'"


def arr(items):
    if items is None:
        return "NULL"
    return "ARRAY[" + ", ".join(q(i) for i in items) + "]::text[]"


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


# --------------------------------------------------------------------------- metadata
# category names group sections for browsing; the section names themselves follow the price list.
CATEGORIES = [
    "Laser Treatments",
    "Injectables & Fillers",
    "Facials & Peels",
    "Skin Rejuvenation & Regenerative",
    "Lifting & Threads",
    "Hair",
    "Body Contouring & Weight",
]

SECTIONS = {
    "LASER HAIR REMOVAL": ("Laser Hair Removal", "Laser Treatments",
        ["laser hair removal", "hair removal", "lhr", "unwanted hair", "laser hair"]),
    "FILLERS (STARTING PRICES)": ("Fillers", "Injectables & Fillers",
        ["filler", "fillers", "lip filler", "chin filler", "cheek filler", "under eye filler",
         "dermal filler", "liquid rhinoplasty"]),
    "HYDRAFACIAL": ("Hydrafacial", "Facials & Peels", ["hydrafacial", "hydra facial", "hydra"]),
    "MONO THREADS": ("Mono Threads", "Lifting & Threads",
        ["mono threads", "monothreads", "mono thread", "monothread"]),
    "BOTOX (KOREAN)": ("Botox (Korean)", "Injectables & Fillers", ["botox", "korean botox"]),
    "HIFU": ("HIFU", "Lifting & Threads", ["hifu"]),
    "LIPOLYTIC INJECTIONS": ("Lipolytic Injections", "Body Contouring & Weight",
        ["lipolytic", "lipolytic injections", "double chin", "love handles"]),
    "SCARLET LASER": ("Scarlet Laser", "Laser Treatments",
        ["scarlet", "scarlet laser", "rf microneedling", "rf + microneedling", "rf + subcision"]),
    "MICRONEEDLING": ("Microneedling", "Skin Rejuvenation & Regenerative",
        ["microneedling", "micro needling", "nanoneedling", "nano needling"]),
    "LONG THREADS": ("Long Threads", "Lifting & Threads",
        ["long threads", "cogs", "pcl cogs", "pdo cogs", "thread lift"]),
    "PRP": ("PRP", "Skin Rejuvenation & Regenerative", ["prp", "platelet rich plasma"]),
    "BOOSTER FILLER": ("Booster Filler", "Injectables & Fillers",
        ["booster filler", "skin booster", "skin boosters", "jalupro", "profhilo"]),
    "STEM CELL": ("Stem Cell", "Skin Rejuvenation & Regenerative", ["stem cell", "stem cells"]),
    "CHEMICAL PEEL": ("Chemical Peel", "Facials & Peels",
        ["peel", "chemical peel", "acne peel", "bien peel", "melasma peel", "glow peel", "yellow peel"]),
    "MELASMA / GLOW COCKTAIL": ("Melasma / Glow Cocktail", "Skin Rejuvenation & Regenerative",
        ["cocktail", "cocktails", "melasma cocktail", "glow cocktail"]),
    "PICO Q SWITCH": ("Pico Q Switch", "Laser Treatments",
        ["pico", "q switch", "pico q switch", "tattoo removal", "tattoo"]),
    "CARBON LASER": ("Carbon Laser", "Laser Treatments", ["carbon laser"]),
    "PDRN": ("PDRN", "Skin Rejuvenation & Regenerative", ["pdrn"]),
    "POLYNUCLEOTIDE": ("Polynucleotide", "Skin Rejuvenation & Regenerative",
        ["polynucleotide", "polynucleotides"]),
    "GLUTATHIONE DRIP": ("Glutathione Drip", "Body Contouring & Weight",
        ["glutathione", "glutathione drip", "drip", "nad drip", "nad"]),
    "EXOSOMES (KOREAN)": ("Exosomes (Korean)", "Skin Rejuvenation & Regenerative",
        ["exosome", "exosomes", "korean exosome", "korean exosomes", "scalp exosome", "scalp exosomes"]),
    "RESILIELLE (AMERICAN)": ("Resilielle (American)", "Skin Rejuvenation & Regenerative",
        ["exosome", "exosomes", "resilielle", "resilience", "american exosome", "scalp exosome", "scalp exosomes"]),
    "INVITRA (AMERICAN)": ("Invitra (American)", "Skin Rejuvenation & Regenerative",
        ["exosome", "exosomes", "invitra", "in vitra", "american exosome", "scalp exosome", "scalp exosomes"]),
    "EXOVEX (AMERICAN)": ("Exovex (American)", "Skin Rejuvenation & Regenerative",
        ["exosome", "exosomes", "exovex", "american exosome", "scalp exosome", "scalp exosomes"]),
    "WEIGHT LOSS INJECTIONS": ("Weight Loss Injections", "Body Contouring & Weight",
        ["weight loss", "weight loss injection", "weight loss injections"]),
    "HAIR TRANSPLANT": ("Hair Transplant", "Hair", ["hair transplant", "hair transplantation"]),
    "GOURI - LIQUID FACE LIFT": ("Gouri - Liquid Face Lift", "Lifting & Threads",
        ["gouri", "liquid face lift", "liquid facelift"]),
    "CO2 FRACTIONAL LASER": ("CO2 Fractional Laser", "Laser Treatments",
        ["co2", "co2 laser", "fractional laser", "co2 fractional laser"]),
}

# poster-only treatment (not in the revised PDF)
EXTRA_TREATMENTS = {
    "Subcision": ("Skin Rejuvenation & Regenerative", ["subcision"], POSTER_ACNE),
}

SECTION_NOTES = {
    "FILLERS (STARTING PRICES)": ("starting_at", "Prices may vary according to brand."),
    "STEM CELL": ("depends_on_brand", "Prices may vary according to brand."),
    "HAIR TRANSPLANT": ("depends_on_graft_count", "Starting price. Prices vary according to graft count."),
    "WEIGHT LOSS INJECTIONS": ("starting_at", "Starting price."),
}

CONCERNS = [
    ("acne_scars", "Acne scars",
     ["acne scar", "acne scars", "acne scarring", "acne marks", "pitted scars", "daag", "dagh", "nishan", "داغ", "نشان"]),
    ("melasma_pigmentation", "Melasma / pigmentation",
     ["melasma", "pigmentation", "hyperpigmentation", "dark spots", "dark patches", "jhaiyan", "jhaian", "jhaiyaan", "جھائیاں"]),
    ("hair_fall", "Hair fall / scalp concerns",
     ["hair fall", "hairfall", "hair loss", "baal gir", "baal jhar", "baldness", "thinning hair", "scalp", "بال گرنا", "بالوں کا گرنا"]),
    ("wrinkles", "Wrinkles / skin ageing",
     ["wrinkle", "wrinkles", "fine lines", "ageing", "aging", "anti aging", "anti-aging", "jhurri", "jhuri", "جھریاں"]),
    ("unwanted_hair", "Laser hair removal / unwanted hair",
     ["unwanted hair", "hair removal", "laser hair", "facial hair", "body hair", "baal hatana", "ان چاہے بال"]),
]

# (concern, treatment, variants or None, source, review_status)
CONCERN_MAP = [
    ("acne_scars", "Scarlet Laser", None, POSTER_ACNE, "approved"),
    ("acne_scars", "CO2 Fractional Laser", ["Face"], POSTER_ACNE, "approved"),
    ("acne_scars", "Subcision", None, POSTER_ACNE, "approved"),
    ("melasma_pigmentation", "PRP", ["PRP", "PRP + Microneedling"], POSTER_MEL, "approved"),
    ("melasma_pigmentation", "Melasma / Glow Cocktail", None, POSTER_MEL + " + price list", "approved"),
    ("melasma_pigmentation", "PDRN", None, POSTER_MEL, "approved"),
    ("melasma_pigmentation", "Polynucleotide", ["Polynucleotide 1%", "Polynucleotide 2%"], POSTER_MEL, "approved"),
    ("melasma_pigmentation", "Exosomes (Korean)", ["1 Billion Growth Factors"],
        POSTER_MEL + " lists 'Face Exosome Rs. 35,000' with no concentration; unconfirmed match", "needs_review"),
    ("melasma_pigmentation", "Chemical Peel", ["Melasma Peel"], "Price list: 'Melasma Peel'", "approved"),
    ("hair_fall", "Exosomes (Korean)", None, POSTER_SCALP, "approved"),
    ("hair_fall", "Resilielle (American)", None, POSTER_SCALP, "approved"),
    ("hair_fall", "Invitra (American)", None, POSTER_SCALP, "approved"),
    ("hair_fall", "Exovex (American)", None, POSTER_SCALP, "approved"),
    ("hair_fall", "Hair Transplant", None, "Inferred from treatment name; hair fall voice note not yet reviewed", "needs_review"),
    ("unwanted_hair", "Laser Hair Removal", None, "Price list: 'Laser Hair Removal'", "approved"),
]

# (treatment, type, text, source, source_reference)  -- all seeded as needs_review
INFO = [
    ("PRP", "description", "Stimulates skin repair and improves skin tone.", POSTER_MEL),
    ("PRP", "description", "PRP + Nano Needling: enhances penetration, boosts collagen and accelerates melasma improvement.", POSTER_MEL),
    ("Melasma / Glow Cocktail", "description", "Targeted depigmentation solutions that reduce pigmentation and even out skin tone.", POSTER_MEL),
    ("PDRN", "description", "Repairs skin, reduces pigmentation and strengthens the skin barrier.", POSTER_MEL),
    ("Polynucleotide", "description", "Polynucleotide (PN): deep skin regeneration that improves texture, tone and pigmentation.", POSTER_MEL),
    ("Exosomes (Korean)", "description", "Face exosomes: advanced regenerative therapy that reduces pigmentation, calms inflammation and restores skin health.", POSTER_MEL),
    ("Subcision", "description", "Releases tight, fibrous bands under the skin to soften depressed scars and improve texture.", POSTER_ACNE),
    ("CO2 Fractional Laser", "description", "CO2 laser resurfaces the skin, stimulates collagen production and reduces scar depth for a smoother, more even tone.", POSTER_ACNE),
    ("Scarlet Laser", "description", "RF Microneedling combines microneedling with radiofrequency energy to boost collagen, tighten skin and reduce the appearance of acne scars. RF + Subcision is a combination approach for deeper and more stubborn scars.", POSTER_ACNE),
    ("Scarlet Laser", "limitation", "Growth boosters such as cocktails, PDRN or skin boosters can be added to a treatment plan. Charges will be as per the selected booster.", POSTER_ACNE),
    ("Exosomes (Korean)", "description", "Exosomes are cell-derived messengers rich in growth factors, proteins and regenerative signals that help repair and rejuvenate hair follicles. They are delivered to the scalp to reduce inflammation and reactivate dormant hair follicles.", POSTER_SCALP),
]
# poster general session information, attached as session_guidance (general, not individual advice)
SESSION_INFO = [
    ("PRP", "Melasma poster: 3 to 4 sessions are recommended for best and long-lasting results. Results vary from patient to patient.", POSTER_MEL),
    ("Scarlet Laser", "Acne scar poster: 3 to 4 sessions are recommended for best and long-lasting results.", POSTER_ACNE),
    ("Exosomes (Korean)", "Scalp exosomes poster: generally 3 to 4 sessions are needed for optimal results.", POSTER_SCALP),
]

FLAGS = [
    ("PDF footer: verify prices before launch", "The supplied price list says: 'Prices transcribed from the supplied clinic booklet, with requested updates. Please verify any entries obscured by glare or cropping before printing.' Every price must be confirmed by the clinic before patient-facing use.", "high"),
    ("No consultation / appointment fee", "Neither the price list nor the posters specify a consultation or appointment fee, or whether it is adjusted against treatment cost. The chatbot answers 'the clinic will confirm' until the clinic supplies the policy.", "high"),
    ("Price basis not stated", "The price list does not say whether prices are per session, per area, per vial or per course unless written (for example 'Body peel (per part)'). The chatbot does not call any price 'per session'.", "high"),
    ("Poster-only price: PRP Rs. 8,000", "The melasma poster lists PRP alone at Rs. 8,000. The revised price list only has PRP + Mesotherapy, PRP + Microneedling, PRP + Subcision and PRP + Mesotherapy + Microneedling. Seeded as needs_review and NOT quoted by the chatbot until approved.", "high"),
    ("Poster-only price: Subcision Rs. 15,000", "The acne scar poster lists Subcision alone at Rs. 15,000. The revised price list only has PRP + Subcision (Rs. 15,000) and RF + Subcision (Rs. 30,000). Seeded as needs_review and NOT quoted by the chatbot until approved.", "high"),
    ("Name difference: PRP + Nano Needling vs PRP + Microneedling", "The melasma poster says 'PRP + Nano Needling Rs. 10,000'; the revised price list says 'PRP + Microneedling Rs. 10,000'. Same price; the price list name is used. Confirm they are the same service.", "medium"),
    ("Spelling: Resilielle / Resilience, Invitra / invitra / In vitra", "The price list spells 'RESILIELLE (AMERICAN)' and 'INVITRA (AMERICAN)'; the scalp poster spells 'Resilience' and 'invitra'. Prices match. The price list spelling is used; the brief wrote 'In vitra'. Confirm correct brand spellings.", "medium"),
    ("Face Exosome Rs. 35,000 (melasma poster)", "The melasma poster lists 'Face Exosome Rs. 35,000' without a concentration. It equals the Korean 1 Billion price, but the match is not confirmed. The mapping to melasma is seeded as needs_review.", "medium"),
    ("Brand-variation note placement", "The price list prints 'Prices may vary according to brand.' under Fillers and again under Stem Cell. It is applied to those two sections only. Confirm whether it also applies to Booster Filler.", "medium"),
    ("Hair Transplant mapped to hair fall: inferred", "Hair Transplant is linked to the hair fall concern only by its name. Mapping seeded as needs_review until the hair fall voice note is reviewed.", "medium"),
    ("Voice notes not yet transcribed", "The five clinic voice notes (acne scars, hair fall, laser hair removal, melasma, wrinkles) could not be transcribed in the build environment. No wrinkle treatments are mapped; no voice-note FAQs are seeded. Run backend/scripts/transcribe_voice_notes.py locally, then review transcripts in the dashboard.", "high"),
    ("Poster session counts are general", "Posters say '3 to 4 sessions' for melasma, acne scars and scalp exosomes. Stored as general poster information (needs_review). The chatbot never applies it to an individual patient; frequency and sessions are set by the doctor.", "medium"),
    ("Add-on boosters: price depends on booster", "The acne scar poster says add-on boosters (cocktails, PDRN, skin boosters) are charged 'as per the selected booster'.", "low"),
    ("Doctor name(s) and working hours", "Doctor name, clinic working days and hours, appointment duration, break rules and confirmation mode are all TEST values (is_confirmed = false). The clinic must supply real values before any patient-facing use.", "high"),
    ("Appointment phone number", "The price list gives 0300 1797919 for appointments and 'Afzal Hospital, Machine Mohalla No. 3, Jhelum' as the address. Both are used as clinic contact details; please confirm.", "low"),
]

SETTINGS = [
    ("clinic_name", "Dr. Sidra Arif", True, "Doctor's own name is used as the clinic name"),
    ("address", "Afzal Hospital, Machine Mohalla No. 3, Jhelum", True, "From price list"),
    ("contact_number", "0300 1797919", True, "From price list: 'For appointments'"),
    ("timezone", "Asia/Karachi", True, "From project brief"),
    ("confirmation_mode", "staff_approval", False, "TEST DEFAULT. Clinic to decide: auto_confirm or staff_approval"),
    ("consultation_fee_pkr", None, False, "Clinic to confirm. Not in price list."),
    ("consultation_fee_policy", None, False, "Clinic to confirm (e.g. adjusted against treatment cost?)"),
    ("default_appointment_duration_minutes", 30, False, "TEST VALUE. Clinic to confirm."),
    ("opening_hours_text", "Mon to Sat, 10:00 to 17:00 (TEST VALUE)", False, "TEST VALUE. Clinic to confirm."),
    ("followup_lead_days", 3, False, "Notify the doctor this many days before a follow-up is due (configurable)"),
    ("appointment_reminder_lead_days", 1, False, "Notify the doctor this many days before a confirmed appointment (configurable)"),
    ("booking_notice_minutes", 60, False, "TEST VALUE. Minimum notice before a slot can be booked"),
    ("max_booking_days_ahead", 60, False, "TEST VALUE. How far ahead patients can book"),
]

DOCTOR_ID = uid("doctor", "test")

# --------------------------------------------------------------------------- parse price list
SKIP = ("AFTAB AFZAL AESTHETICS", "UPDATED TREATMENT", "For appointments", "Prices transcribed", "glare or cropping", "printing. Treatment")
ROW = re.compile(r"^\s{2,}(?P<name>\S.*?)\s{2,}Rs\.\s*(?P<amt>[\d,]+)\s*$")
HEAD = re.compile(r"^\s?(?P<h>[A-Z0-9][A-Z0-9 ()/+&.\-]*[A-Z0-9)])\s*$")


def parse():
    sections = {}       # heading -> list[(variant, amount)]
    order = []
    notes = {}          # heading -> list[str]
    cur = None
    priced = 0
    for raw in SRC.read_text().splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        if "AFTAB AFZAL AESTHETICS |" in line or any(line.strip().startswith(s) for s in SKIP):
            continue
        m = ROW.match(line)
        if m and cur:
            sections[cur].append((m["name"].strip(), int(m["amt"].replace(",", ""))))
            priced += 1
            continue
        h = HEAD.match(line)
        if h and h["h"] in SECTIONS:
            cur = h["h"]
            sections[cur] = []
            order.append(cur)
            continue
        if cur and line.strip():
            notes.setdefault(cur, []).append(line.strip())
    return sections, order, notes, priced


def main():
    sections, order, notes, priced = parse()
    missing = set(SECTIONS) - set(order)
    if missing or priced != EXPECTED_PRICED_ROWS:
        sys.exit(f"PARSE CHECK FAILED: priced rows={priced} (expected {EXPECTED_PRICED_ROWS}); missing sections={missing}")
    print(f"parsed {len(order)} sections, {priced} priced rows from the price list")

    out = ["-- GENERATED by backend/scripts/generate_seed.py. Do not edit by hand; re-run the script.",
           "-- Source of truth for prices: " + PDF_REF, "begin;", ""]

    # categories
    for i, c in enumerate(CATEGORIES):
        out.append(f"insert into treatment_categories (id, name, description, display_order) values "
                   f"({q(uid('cat', c))}, {q(c)}, {q('Grouping for browsing. Section names follow the clinic price list.')}, {i});")

    tid = {}
    price_rows = 0
    t_order = 0
    for h in order:
        name, cat, aliases = SECTIONS[h]
        tid[name] = uid("treatment", name)
        t_order += 1
        out.append(f"insert into treatments (id, category_id, name, normalized_name, source_reference, display_order) values "
                   f"({q(tid[name])}, {q(uid('cat', cat))}, {q(name)}, {q(norm(name))}, {q(PDF_REF + ' section: ' + h)}, {t_order});")
        for a in sorted(set(aliases + [norm_text_u(x) for x in EXTRA_ALIASES.get(name, [])] + [norm(name)])):
            out.append(f"insert into treatment_aliases (id, treatment_id, alias) values ({q(uid('alias', name, a))}, {q(tid[name])}, {q(a)});")
        default_type, default_note = SECTION_NOTES.get(h, ("fixed", None))
        for i, (variant, amt) in enumerate(sections[h]):
            ptype, pnote = "fixed", None
            if h in SECTION_NOTES:
                ptype, pnote = default_type, default_note
            if h == "BOOSTER FILLER" and "starting price" in variant.lower():
                ptype, pnote = "starting_at", "Starting price."
            out.append(
                "insert into treatment_prices (id, treatment_id, variant_name, price_pkr, price_type, price_note, source_type, source_reference, review_status, display_order) values "
                f"({q(uid('price', name, variant))}, {q(tid[name])}, {q(variant)}, {amt}, {q(ptype)}, {q(pnote)}, 'price_list', {q(PDF_REF)}, 'approved', {i});")
            price_rows += 1
        # conditional rows written as notes in the PDF
        for n in notes.get(h, []):
            if n.startswith("Body peel"):
                out.append("insert into treatment_prices (id, treatment_id, variant_name, price_pkr, price_type, price_note, source_type, source_reference, review_status, display_order) values "
                           f"({q(uid('price', name, 'Body peel'))}, {q(tid[name])}, 'Body peel (per part)', NULL, 'depends_on_area', {q('Depends on area covered.')}, 'price_list', {q(PDF_REF)}, 'approved', 99);")
                price_rows += 1
            elif n.startswith("Tattoo removal"):
                out.append("insert into treatment_prices (id, treatment_id, variant_name, price_pkr, price_type, price_note, source_type, source_reference, review_status, display_order) values "
                           f"({q(uid('price', name, 'Tattoo removal'))}, {q(tid[name])}, 'Tattoo removal', NULL, 'quote_required', {q('According to size of tattoo.')}, 'price_list', {q(PDF_REF)}, 'approved', 99);")
                price_rows += 1

    # poster-only treatment + prices (needs_review: never quoted until approved)
    for name, (cat, aliases, src) in EXTRA_TREATMENTS.items():
        tid[name] = uid("treatment", name)
        t_order += 1
        out.append(f"insert into treatments (id, category_id, name, normalized_name, source_reference, display_order) values "
                   f"({q(tid[name])}, {q(uid('cat', cat))}, {q(name)}, {q(norm(name))}, {q(src + ' (not in revised price list)')}, {t_order});")
        for a in aliases:
            out.append(f"insert into treatment_aliases (id, treatment_id, alias) values ({q(uid('alias', name, a))}, {q(tid[name])}, {q(a)});")
    poster_prices = [
        ("Subcision", "Subcision", 15000, POSTER_ACNE),
        ("PRP", "PRP", 8000, POSTER_MEL),
    ]
    for tname, variant, amt, src in poster_prices:
        out.append("insert into treatment_prices (id, treatment_id, variant_name, price_pkr, price_type, price_note, source_type, source_reference, review_status, display_order) values "
                   f"({q(uid('price', tname, variant, 'poster'))}, {q(tid[tname])}, {q(variant)}, {amt}, 'fixed', 'Poster-only price; not in revised price list. Clinic to confirm.', 'poster', {q(src)}, 'needs_review', 90);")

    # concerns + mappings
    cid = {}
    for slug, name, aliases in CONCERNS:
        cid[slug] = uid("concern", slug)
        out.append(f"insert into concerns (id, slug, name, aliases) values ({q(cid[slug])}, {q(slug)}, {q(name)}, {arr(aliases)});")
    for slug, tname, variants, src, status in CONCERN_MAP:
        out.append("insert into treatment_concerns (id, treatment_id, concern_id, variant_names, source_reference, review_status) values "
                   f"({q(uid('tc', slug, tname))}, {q(tid[tname])}, {q(cid[slug])}, {arr(variants)}, {q(src)}, {q(status)});")

    # information (needs_review)
    for i, (tname, itype, text, src) in enumerate(INFO):
        out.append("insert into treatment_information (id, treatment_id, information_type, answer, source_type, source_reference, review_status) values "
                   f"({q(uid('info', tname, str(i)))}, {q(tid[tname])}, {q(itype)}, {q(text)}, 'poster', {q(src)}, 'needs_review');")
    for i, (tname, text, src) in enumerate(SESSION_INFO):
        out.append("insert into treatment_information (id, treatment_id, information_type, answer, source_type, source_reference, review_status) values "
                   f"({q(uid('sinfo', tname, str(i)))}, {q(tid[tname])}, 'session_guidance', {q(text)}, 'poster', {q(src)}, 'needs_review');")

    # flags, settings
    for topic, detail, sev in FLAGS:
        out.append(f"insert into data_review_flags (id, topic, detail, severity) values ({q(uid('flag', topic))}, {q(topic)}, {q(detail)}, {q(sev)});")
    for k, v, conf, note in SETTINGS:
        val = "NULL" if v is None else q(__import__("json").dumps(v)) + "::jsonb"
        out.append(f"insert into clinic_settings (key, value, is_confirmed, note) values ({q(k)}, {val}, {q(conf)}, {q(note)});")

    # TEST doctor + schedules (clearly labelled)
    out.append(f"insert into doctors (id, name, role, is_name_confirmed) values ({q(DOCTOR_ID)}, 'Dr. Sidra Arif', 'Aesthetic Physician', true);")
    for wd in range(0, 6):  # Mon..Sat
        out.append("insert into doctor_schedules (id, doctor_id, weekday, start_time, end_time, slot_duration_minutes, break_start, break_end, note) values "
                   f"({q(uid('sched', str(wd)))}, {q(DOCTOR_ID)}, {wd}, '10:00', '17:00', 30, '13:00', '14:00', 'TEST VALUE. Clinic to confirm working hours, duration and breaks.');")
    out += ["", "commit;", ""]
    OUT_REF.write_text("\n".join(out))
    print(f"wrote {OUT_REF.relative_to(ROOT)}: {len(tid)} treatments, {price_rows} price-list rows (+{len(poster_prices)} poster-only, needs_review)")

    # ------------------------------------------------------------- demo data (TEST ONLY)
    P = {k: uid("patient", k) for k in "ABC"}
    demo = ["-- GENERATED. DEMO / TEST DATA ONLY. Fake names and phone numbers. Never load into a real clinic database.", "begin;"]
    patients = [("A", "Demo Patient A (test)", "03000000001", "existing"),
                ("B", "Demo Patient B (test)", "03000000002", "existing"),
                ("C", "Demo Patient C (test)", "03000000003", "existing")]
    for k, n, ph, pt in patients:
        demo.append(f"insert into patients (id, full_name, phone, phone_normalized, patient_type, notes) values ({q(P[k])}, {q(n)}, {q(ph)}, {q(ph)}, {q(pt)}, 'Demo record for local testing.');")

    def appt(key, pk, tname, day_off, start, end, status, concern, src="local_chatbot"):
        tref = q(tid[tname]) if tname else "NULL"
        demo.append("insert into appointments (id, patient_id, doctor_id, treatment_id, appointment_date, start_time, end_time, status, patient_concern, booking_source) values "
                    f"({q(uid('appt', key))}, {q(P[pk])}, {q(DOCTOR_ID)}, {tref}, current_date + ({day_off}), '{start}', '{end}', {q(status)}, {q(concern)}, {q(src)});")

    appt("a1", "A", "Exosomes (Korean)", 2, "10:00", "10:30", "confirmed", "Hair fall (demo)")
    appt("a0", "A", "Exosomes (Korean)", -30, "11:00", "11:30", "completed", "Hair fall (demo)")
    appt("b1", "B", "PRP", 1, "11:00", "11:30", "pending_approval", "Pigmentation (demo)")
    appt("b0", "B", "PRP", -10, "12:00", "12:30", "no_show", "Pigmentation (demo)")
    appt("c1", "C", "Laser Hair Removal", 0, "15:00", "15:30", "confirmed", "Laser hair removal (demo)", "staff")
    appt("c0", "C", "Laser Hair Removal", -60, "10:30", "11:00", "completed", "Laser hair removal (demo)")

    def plan(key, pk, tname, start_off, planned, completed, next_off, status, freq, note):
        demo.append("insert into treatment_plans (id, patient_id, doctor_id, treatment_id, start_date, planned_sessions, completed_sessions, next_followup_date, status, frequency_description, doctor_instructions) values "
                    f"({q(uid('plan', key))}, {q(P[pk])}, {q(DOCTOR_ID)}, {q(tid[tname])}, current_date + ({start_off}), {planned}, {completed}, "
                    f"{('current_date + (' + str(next_off) + ')') if next_off is not None else 'NULL'}, {q(status)}, {q(freq)}, {q(note)});")
        for n in range(1, planned + 1):
            st = "completed" if n <= completed else "planned"
            cd = f"current_date + ({start_off} + {(n - 1) * 30})" if n <= completed else "NULL"
            sd = f"current_date + ({start_off} + {(n - 1) * 30})"
            demo.append("insert into treatment_sessions (id, treatment_plan_id, session_number, scheduled_date, completed_date, status) values "
                        f"({q(uid('sess', key, str(n)))}, {q(uid('plan', key))}, {n}, {sd}, {cd}, {q(st)});")

    plan("pa", "A", "Exosomes (Korean)", -70, 6, 2, 2, "active", "Monthly (TEST DATA entered as if by the doctor)", "TEST DATA. Not a real clinical plan.")
    plan("pb", "B", "PRP", -100, 4, 1, -5, "active", "Every 4 weeks (TEST DATA)", "TEST DATA. Follow-up is overdue on purpose to exercise the scheduler.")
    plan("pc", "C", "Laser Hair Removal", -200, 6, 6, None, "completed", "Monthly (TEST DATA)", "TEST DATA.")
    demo += ["commit;", ""]
    OUT_DEMO.write_text("\n".join(demo))
    print(f"wrote {OUT_DEMO.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
