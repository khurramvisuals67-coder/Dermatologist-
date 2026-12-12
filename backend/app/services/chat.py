"""Chat orchestrator.

Flow per message: load session -> detect language -> hard-coded routing (menu taps, keyword rules, SQL retrieval) ->
ONLY if nothing matched: a bounded tool-calling agent (the LLM picks ONE whitelisted tool, the backend executes it).
Every reply is rendered by the backend from database rows or fixed translated strings. The LLM never reads or writes the
database, never writes treatment/price/medical text, and never decides slots or confirmation status."""
import json
import re
import time
from datetime import date, timedelta

from ..db import conn, fetch_all, fetch_one, today_local
from . import booking as bk
from . import i18n, llm, retrieval
from .clinic import confirmed_setting, extract_phone, normalize_phone, setting
from .dateparse import parse_date, parse_time_pref
from .lang import detect_language
from .notifications import create_notification
from .textfmt import fmt_date as _fmt_date, fmt_time as _fmt_time, ref as _ref

# ----------------------------------------------------------------------------- intent rules
CLINICAL_RE = re.compile(
    r"\b(pregnan\w*|breast ?feed\w*|medicines?|medications?|dawai|dawa|tablets?|antibiotics?|prescri\w*|allerg\w*|"
    r"reactions?|rash|swell\w*|bleed\w*|infect\w*|side ?effects?|emergency|urgent|cancer|diagnos\w*|complications?|"
    r"pain\w*|burning|itch\w*|pus|fever|hamal|haml|bukhar|zakhm)\b|حمل|دوا|ادویات|الرجی|انفیکشن|خون|بخار|درد"
)
SUITABILITY_RE = re.compile(
    r"(do i have|am i suitable|suitable for me|is it safe|safe for me|best for me|which (one|treatment)( is)? (is )?(best|right)|"
    r"kya mujhe|mere liye (best|theek|munasib)|should i (get|do|take)|can i (get|do|take)|recommend)")
FEE_RE = re.compile(r"((consultation|appointment|visit|doctor|checkup|check-up)\s*(fee|fees|charges?|cost)|\bfees?\b|fee kya|"
                    r"consultation (kitni|kitna|ki)|فیس)")
BOOK_STRONG_RE = re.compile(
    r"\b(book|booking|schedule|reserve)\b|karni hai|karwani|karwana|lena hai|leni hai|lagwana|appointment (chahiye|chahye|lena|leni|do|dena)|"
    r"(want|need|like|make|get) (to )?(an? )?(appointment|consultation)|اپائنٹمنٹ (لینی|بک|چاہیے)|بک کر")
BOOK_WEAK_RE = re.compile(r"\b(appointment|apointment|appt|consultation)\b|اپائنٹمنٹ")
MY_RE = re.compile(r"\b(my|mera|meri|mere|mujhe|mujhay|am i|have i)\b.*\b(appointments?|sessions?|treatments?|plan|follow ?-?up|visit|next|baqi|baaqi|remaining|completed|started|receiving)\b|"
                   r"\b(sessions?|follow ?-?up|treatment) (left|remaining|baqi|baaqi)\b|\bnext appointment\b|میرا|میری|میرے")
PLAN_WORD_RE = re.compile(r"session|plan|treatment|follow|baqi|baaqi|remaining|completed|started|receiving|علاج|سیشن")
CHANGE_RE = re.compile(r"\b(cancel|reschedule|change|move|postpone|shift)\b|cancel|منسوخ|تبدیل")
CLINIC_RE = re.compile(r"\b(where|address|location|located|directions?|timings?|hours|open|opening|closing|contact|phone|kahan|pata)\b|کہاں|پتہ|ٹائمنگ")
INFO_Q_RE = re.compile(r"\b(procedure|process|how (does|do|is|long|many|much time)|side ?effects?|pain|painful|downtime|recovery|after ?care|aftercare|"
                       r"sessions?|duration|safe|safety|kaise|tareeq\w*|tarika|kitne session|dard|kya hota)\b|طریقہ|سیشن|درد")
CATALOG_RE = re.compile(r"\b(treatments?|services?|procedures?|offer|provide|menu)\b|price list|علاج|خدمات")
PRICE_RE = re.compile(r"\b(price|prices|cost|rate|rates|kitna|kitni|kitne|qeemat|keemat|charges?|rs)\b|قیمت|کتنا|کتنی")
GREET_RE = re.compile(r"^\s*(hi|hello|hey|salam|salaam|assalam\w*|aoa|good (morning|evening|afternoon))\b|^\s*السلام")
THANKS_RE = re.compile(r"\b(thanks|thank you|shukriya|shukria|jazak\w*)\b|شکریہ")
CHANGE_DATE_RE = re.compile(r"\b(change|another|different|other|doosri|dusri)\b.*\b(date|day|tareekh|din)\b|choose another|تاریخ")
NO_RE = re.compile(r"^\s*(no|nope|nahi|nahin|none|nothing|skip|na|نہیں|کچھ نہیں)\s*[.!]*\s*$", re.I)
STOP_RE = re.compile(r"^\s*(cancel|stop|nevermind|never mind|quit|exit|rehne do|chhor do|choro|رہنے دیں)\s*[.!]*\s*$", re.I)
NAME_BAD = re.compile(r"\b(price|prices|cost|book|booking|appointment|treatment|fee|kya|kitna|hello|hi|salam|help|want|need|location|where)\b|\d|\?", re.I)


STATUS_RE = re.compile(
    r"\b(status|confirm\w*|approv\w*|accepted|manzoor)\b.*\b(appointment|request|booking|apointment)\b|"
    r"\b(appointment|request|booking|apointment)\b.*\b(status|confirm\w*|approv\w*|accepted|manzoor)\b|\bcf[0-9a-f]{8}\b|\breference\b|"
    r"\b(did|has|have) (the )?(doctor|clinic)\b.*\b(reply|respond|confirm|approve)|\bany (reply|response|update)\b")
HELP_RE = re.compile(r"^\s*(help|menu|options|start|what can you (do|help)|kya kar sakte|madad)\b|^\s*مدد")
HUMAN_RE = re.compile(r"\b(human|real person|receptionist|operator|manager|staff|talk to (a |the )?(doctor|person|someone)|speak (to|with)|call me|call back|insaan|insan|banda|bande se)\b|"
                      r"\b(doctor|dr|staff|receptionist|koi|kisi|insaan|insan|banday|bande|asal)\s+(se\s+)?(baat|bat|raabta|rabta)\b|\bbaat\s+(karni|karna|karwa|karao|krni|krna)\b|"
                      r"\b(raabta|rabta)\s+(karna|karwa|karao|karein)\b|\bcall\s+(karo|kar do|karna|karein)\b|کسی سے بات|ڈاکٹر سے بات|بات کر")
BYE_RE = re.compile(r"^\s*(bye|goodbye|khuda hafiz|allah hafiz|ok bye|see you)\b")
ACK_RE = re.compile(r"^\s*(ok|okay|k|alright|theek hai|thik hai|acha|accha|haan|han|yes|ji|sure|cool|great|nice)\s*[.!]*\s*$|^\s*(ٹھیک ہے|جی|اچھا)\s*[.!]*\s*$")


def rule_intent(message: str) -> str:
    m = message.lower()
    if CLINICAL_RE.search(m):
        return "clinical_advice"
    if STATUS_RE.search(m) and not BOOK_STRONG_RE.search(m):
        return "appointment_status"
    if HELP_RE.search(m):
        return "help"
    if HUMAN_RE.search(m):
        return "human"
    if BYE_RE.search(m):
        return "bye"
    if ACK_RE.search(m):
        return "ack"
    if FEE_RE.search(m):
        return "fee"
    strong_book = bool(BOOK_STRONG_RE.search(m))
    if MY_RE.search(m) and not strong_book:
        if CHANGE_RE.search(m):
            return "change_appointment"
        return "my_plan" if PLAN_WORD_RE.search(m) else "my_appointments"
    if CHANGE_RE.search(m) and BOOK_WEAK_RE.search(m) and not strong_book:
        return "change_appointment"
    if strong_book:
        return "booking"
    if CLINIC_RE.search(m) and not PRICE_RE.search(m):
        return "clinic_info"
    if BOOK_WEAK_RE.search(m):
        return "booking"
    if GREET_RE.search(m) and len(m.split()) <= 6 and not CATALOG_RE.search(m) and not BOOK_STRONG_RE.search(m):
        return "greeting"
    if THANKS_RE.search(m):
        return "thanks"
    return "other"


# ----------------------------------------------------------------------------- helpers
def _phone(c) -> str:
    return str(setting(c, "contact_number", "the clinic"))


def _money(n: int) -> str:
    return f"Rs. {n:,}"


def describe_price(p: dict, lang: str) -> str:
    amt, typ = p["price_pkr"], p["price_type"]
    W = i18n.PRICE_WORDS
    if amt is None:
        return W["area"][lang] if typ == "depends_on_area" else W["quote"][lang]
    base = _money(amt)
    if typ == "starting_at":
        return f"{W['starting_at'][lang]} {base}"
    if typ == "depends_on_brand":
        return f"{base} ({W['brand'][lang]})"
    if typ == "depends_on_graft_count":
        return f"{base} ({W['graft'][lang]})"
    return base


def _cards(treatments: list[dict], lang: str) -> list[dict]:
    return [{"treatment": t["name"], "items": [{"variant": p["variant"], "price": describe_price(p, lang), "price_pkr": p["price_pkr"],
                                                "price_type": p["price_type"]} for p in t["prices"]]} for t in treatments]


def _plain_prices(treatments: list[dict], lang: str) -> str:
    lines = []
    for t in treatments:
        parts = "; ".join(f"{p['variant']}: {describe_price(p, lang)}" for p in t["prices"])
        lines.append(f"• {t['name']} - {parts}")
    return "\n".join(lines)


def _reply(text, intent, lang, **kw) -> dict:
    return {"reply": text, "intent": intent, "language": lang, "quick_replies": kw.pop("quick_replies", []),
            "slots": kw.pop("slots", []), "cards": kw.pop("cards", []), "needs_verification": kw.pop("needs_verification", False),
            "booking": kw.pop("booking", None), "text_has_prices": kw.pop("text_has_prices", False),
            "form": kw.pop("form", None),
            "calendar": kw.pop("calendar", None),
            "record_ids": kw.pop("record_ids", None)}


# ----------------------------------------------------------------------------- answers
def _label(t: dict, p: dict) -> str:
    v = p["variant"]
    if "starting" in v.lower() or tokens_of(v) <= tokens_of(t["name"]):
        return t["name"]
    return f"{t['name']} – {v}"


def tokens_of(x: str) -> set:
    from .lang import tokens
    return tokens(x)


def answer_treatments(c, message: str, lang: str, ctx_ids=None, variant_ok: bool = False) -> dict:
    """Deterministic answer built from database rows (exact prices). The LLM never writes treatment text."""
    phone = _phone(c)
    r = retrieval.search_treatments(c, message, ctx_ids, variant_ok)
    if not r["treatments"] and not r["unpriced_treatments"]:
        text = i18n.t("concern_none" if r["concerns"] else "no_match", lang, phone=phone)
        return _reply(text, "treatment_info", lang, quick_replies=i18n.quick_replies(lang)[1:2])
    ts = r["treatments"]
    rec = {"treatments": [str(t["id"]) for t in ts]}
    book = i18n.quick_replies(lang)[1:2]
    if len(ts) == 1:     # next step in the guided flow: details of the treatment just shown
        book = [_chip(i18n.t("menu_details", lang), f"menu:info:{ts[0]['id']}")] + book
    names = ", ".join([t["name"] for t in ts] or r["unpriced_treatments"])
    low = message.lower()

    # questions about procedure / sessions / aftercare: ONLY clinic-approved written information, never model knowledge
    if INFO_Q_RE.search(low) and not (r["concerns"] and not r["named_directly"]):
        with_info = [t for t in ts if t["approved_information"]]
        if with_info:
            text = "\n\n".join(_info_block(t["name"], t["approved_information"]) for t in with_info) + "\n\n" + i18n.t("info_foot", lang)
        else:
            text = i18n.t("info_pending", lang, name=names, phone=phone)
        cards = _cards(ts, lang) if (ts and PRICE_RE.search(low)) else []
        return _reply(text, "treatment_info", lang, cards=cards, quick_replies=book, record_ids=rec)

    if r["concerns"] and not r["named_directly"]:
        text = i18n.PRICE_WORDS["intro_concern"][lang].format(concern=", ".join(r["concerns"]))
        cards = _cards(ts, lang)
    elif len(ts) == 1 and len(ts[0]["prices"]) == 1:
        p = ts[0]["prices"][0]
        text, cards = f"{_label(ts[0], p)}: {describe_price(p, lang)}", []
    else:
        key = "prices_for" if PRICE_RE.search(low) else "yes_offer"
        text, cards = i18n.t(key, lang, names=names), _cards(ts, lang)
    if r["unpriced_treatments"]:
        text += "\n" + i18n.PRICE_WORDS["unpriced"][lang].format(names=", ".join(r["unpriced_treatments"]))
    return _reply(text, "treatment_info", lang, cards=cards, text_has_prices=not cards, quick_replies=book, record_ids=rec)


def answer_fee(c, lang: str) -> dict:
    fee = confirmed_setting(c, "consultation_fee_pkr")
    policy = confirmed_setting(c, "consultation_fee_policy") or ""
    if fee is None:
        return _reply(i18n.t("fee_unknown", lang, phone=_phone(c)), "fee", lang, quick_replies=i18n.quick_replies(lang)[1:2])
    return _reply(i18n.t("fee_known", lang, fee=f"{int(fee):,}", policy=policy).strip(), "fee", lang)


def answer_clinic_info(c, lang: str) -> dict:
    hours = confirmed_setting(c, "opening_hours_text") or i18n.t("hours_unknown", lang)
    text = i18n.t("clinic_info", lang, clinic=setting(c, "clinic_name", "The clinic"), address=setting(c, "address", ""),
                  phone=_phone(c), hours=hours)
    return _reply(text, "clinic_info", lang, quick_replies=i18n.quick_replies(lang)[1:2])


# ----------------------------------------------------------------------------- existing-patient answers
def answer_my_appointments(c, patient_id, lang: str) -> dict:
    today = today_local()
    up = fetch_all(c, """select a.appointment_date, a.start_time, a.status, t.name as treatment from appointments a
                         left join treatments t on t.id = a.treatment_id
                         where a.patient_id=%s and a.appointment_date >= %s and a.status in ('requested','pending_approval','confirmed','rescheduled')
                         order by a.appointment_date, a.start_time limit 5""", (patient_id, today))
    prev = fetch_one(c, """select appointment_date, status from appointments where patient_id=%s and appointment_date < %s
                           order by appointment_date desc limit 1""", (patient_id, today))
    lines = []
    if up:
        lines.append(i18n.t("appts_head", lang))
        for a in up:
            tm = _fmt_time(a["start_time"].strftime("%H:%M"))
            tr = f" - {a['treatment']}" if a["treatment"] else ""
            lines.append(f"• {_fmt_date(a['appointment_date'])}, {tm} ({i18n.status_word(a['status'], lang)}){tr}")
    else:
        lines.append(i18n.t("appts_none", lang))
    if prev:
        lines.append(i18n.t("appts_prev", lang, date=_fmt_date(prev["appointment_date"]), status=i18n.status_word(prev["status"], lang)))
    return _reply("\n".join(lines), "my_appointments", lang)


def answer_my_plan(c, patient_id, lang: str) -> dict:
    plans = fetch_all(c, """select p.*, t.name as treatment from treatment_plans p join treatments t on t.id=p.treatment_id
                            where p.patient_id=%s and p.status in ('active','paused') order by p.start_date""", (patient_id,))
    if not plans:
        return _reply(i18n.t("plans_none", lang), "my_plan", lang)
    lines = [i18n.t("plans_head", lang)]
    for p in plans:
        done = fetch_one(c, "select count(*) n from treatment_sessions where treatment_plan_id=%s and status='completed'", (p["id"],))["n"]
        nxt = _fmt_date(p["next_followup_date"]) if p["next_followup_date"] else i18n.t("not_scheduled", lang)
        if p["planned_sessions"]:
            lines.append("• " + i18n.t("plan_line_planned", lang, treatment=p["treatment"], done=done, planned=p["planned_sessions"],
                                       left=max(p["planned_sessions"] - done, 0), next=nxt))
        else:
            lines.append("• " + i18n.t("plan_line_open", lang, treatment=p["treatment"], done=done, next=nxt))
    lines.append(i18n.t("plan_foot", lang))
    return _reply("\n".join(lines), "my_plan", lang)


# ----------------------------------------------------------------------------- guided menu (hard-coded, zero LLM tokens)
def _chip(label: str, value: str) -> dict:
    return {"label": label, "value": value}


def menu_root(c, lang: str, text_key: str = "menu_root") -> dict:
    cats = retrieval.menu_categories(c)
    return _reply(i18n.t(text_key, lang), "menu", lang, quick_replies=[_chip(x["name"], f"menu:cat:{x['id']}") for x in cats])


def menu_category(c, cat_id, lang: str) -> dict:
    cats = {str(x["id"]): x["name"] for x in retrieval.menu_categories(c)}
    if str(cat_id) not in cats:
        return menu_root(c, lang)
    ts = retrieval.menu_treatments(c, cat_id)
    if len(ts) == 1:
        return menu_treatment(c, ts[0]["id"], lang)
    chips = [_chip(t["name"], f"menu:t:{t['id']}") for t in ts]
    return _reply(i18n.t("menu_cat", lang, cat=cats[str(cat_id)]), "menu", lang, quick_replies=chips)


def _after_treatment_chips(t: dict, lang: str, details: bool = True) -> list[dict]:
    chips = []
    if details:
        chips.append(_chip(i18n.t("menu_details", lang), f"menu:info:{t['id']}"))
    chips.append(_chip(i18n.t("menu_book", lang), f"menu:book:{t['id']}"))
    if t.get("category_id"):
        chips.append(_chip(i18n.t("menu_back_cat", lang, cat=t.get("category") or ""), f"menu:cat:{t['category_id']}"))
    return chips


def menu_treatment(c, tid, lang: str) -> dict:
    t = retrieval.get_treatment_full(c, tid)
    if not t or not t["prices"]:
        return menu_root(c, lang)
    return _reply(i18n.t("prices_for", lang, names=t["name"]), "treatment_info", lang, cards=_cards([t], lang),
                  quick_replies=_after_treatment_chips(t, lang), record_ids={"treatments": [str(t["id"])]})


INFO_ORDER = {"description": 0, "faq": 1, "session_guidance": 2, "preparation": 3, "aftercare": 4, "limitation": 5}


def _info_block(name: str, infos: list[dict]) -> str:
    """Clinic-approved wording, verbatim, as a bullet list (works the same on the web and on WhatsApp)."""
    seen, lines = set(), []
    for i in sorted(infos, key=lambda x: INFO_ORDER.get(x["type"], 9)):
        if i["text"] not in seen:
            seen.add(i["text"])
            lines.append(f"• {i['text']}")
    return f"{name}\n" + "\n".join(lines)


def menu_info(c, tid, lang: str) -> dict:
    t = retrieval.get_treatment_full(c, tid)
    if not t:
        return menu_root(c, lang)
    if t["approved_information"]:
        text = _info_block(t["name"], t["approved_information"]) + "\n\n" + i18n.t("info_foot", lang)
    else:
        text = i18n.t("info_pending", lang, name=t["name"], phone=_phone(c))
    chips = [_chip(i18n.t("menu_book", lang), f"menu:book:{t['id']}"), _chip(i18n.t("menu_back_prices", lang), f"menu:t:{t['id']}")]
    return _reply(text, "treatment_info", lang, quick_replies=chips, record_ids={"treatments": [str(t["id"])]})


MENU_RE = re.compile(r"^menu:(root|cat|t|info|book)(?::([0-9a-fA-F-]{36}))?$")


def handle_menu(c, sess, message: str, lang: str, state: dict) -> dict | None:
    m = MENU_RE.match(message.strip())
    if not m:
        return None
    kind, ident = m.group(1), m.group(2)
    if kind == "root" or not ident:
        return menu_root(c, lang)
    if kind == "cat":
        return menu_category(c, ident, lang)
    if kind == "t":
        return menu_treatment(c, ident, lang)
    if kind == "info":
        return menu_info(c, ident, lang)
    return start_booking(c, sess, "", lang, state, treatment_id=ident)


# ----------------------------------------------------------------------------- numbered options (WhatsApp-ready)
def _resolve_option(message: str, state: dict) -> dict | None:
    """'2' or the typed label of an option we just offered -> that option. Lets a text-only channel (WhatsApp) use every
    menu without buttons, and lets web users type instead of tapping."""
    opts = state.get("opts") or []
    if not opts:
        return None
    m = message.strip().rstrip(".)")
    if re.fullmatch(r"\d{1,2}", m):
        i = int(m) - 1
        return opts[i] if 0 <= i < len(opts) else None
    low = m.lower().strip(" !?")
    for o in opts:
        if o["label"].lower() == low:
            return o
    return None


def channel_text(out: dict, lang: str) -> str:
    """The whole reply as plain text (cards + numbered options), for channels without buttons/cards such as WhatsApp."""
    parts = [out["reply"]]
    for card in out.get("cards") or []:
        parts.append("\n".join([f"*{card['treatment']}*"] + [f"• {it['variant'] or 'Price'}: {it['price']}" for it in card["items"]]))
    qr = out.get("quick_replies") or []
    if qr:
        parts.append("\n".join(f"{i}. {q['label']}" for i, q in enumerate(qr, 1)) + "\n\n" + i18n.t("opt_hint", lang))
    return "\n\n".join(p for p in parts if p)


CATALOG_WORDS = ["treatments", "treatment", "services", "procedures", "options"]
WHAT_HAVE_RE = re.compile(r"\bwhat (do |all |else )?(you|u|ya|yall) (have|offer|do|provide)\b|\bkya kya (hai|hain|karte)|\b(all|list|show) (your )?(treatments|services)")


def _catalog_like(low: str) -> bool:
    """Catalog questions, typo-tolerant ('tell me more treaatmnets what u have')."""
    if CATALOG_RE.search(low) or WHAT_HAVE_RE.search(low):
        return True
    import difflib
    return any(difflib.get_close_matches(tok, CATALOG_WORDS, n=1, cutoff=0.75) for tok in re.findall(r"[a-z]{6,}", low))


# ----------------------------------------------------------------------------- appointment status / help / human
def answer_status(c, sess_id, lang: str) -> dict:
    """Only appointments requested from THIS chat session (the secret token proves ownership); nothing else."""
    rows = fetch_all(c, """select id, appointment_date, start_time, status from appointments
                           where chat_session_id=%s and appointment_date >= current_date - 1 order by created_at desc limit 3""", (sess_id,))
    if not rows:
        return _reply(i18n.t("st_none", lang), "appointment_status", lang, quick_replies=[_chip(i18n.t("my_appts_chip", lang), "show my appointments")])
    lines = []
    for a in rows:
        key = {"confirmed": "st_confirmed", "cancelled": "st_cancelled"}.get(a["status"], "st_pending")
        lines.append(i18n.t(key, lang, date=_fmt_date(a["appointment_date"]), time=_fmt_time(a["start_time"].strftime("%H:%M")), ref=_ref(a["id"])))
    return _reply("\n\n".join(lines), "appointment_status", lang)


def answer_human(c, sess, message: str, lang: str) -> dict:
    who = "an unverified visitor"
    if sess["verified_patient_id"]:
        p = fetch_one(c, "select full_name, phone from patients where id=%s", (sess["verified_patient_id"],))
        who = f"{p['full_name']} ({p['phone']})"
    create_notification(c, ntype="staff_task", title="Chat visitor wants to talk to staff",
                        message=f"{who} asked in the chatbot: \"{message[:200]}\"", patient_id=sess["verified_patient_id"],
                        dedupe_key=f"human:{sess['id']}:{date.today().isoformat()}")
    return _reply(i18n.t("human_done", lang, phone=_phone(c)), "human", lang)


# ----------------------------------------------------------------------------- booking: ONE form instead of many chat turns
def _doctors(c) -> list[dict]:
    return fetch_all(c, "select id, name from doctors where is_active order by created_at")


def _explicit_name(s: str) -> str | None:
    m = re.search(r"(?:my name is|i am|i'm|this is|mera naam|mera name|میرا نام)\s+([A-Za-z؀-ۿ][A-Za-z؀-ۿ .'-]{1,50}?)(?:\s+(?:and|aur|hai|my|phone|number|mobile)\b|[,.]|$)", s, re.I)
    return m.group(1).strip() if m and 1 <= len(m.group(1).split()) <= 5 and not NAME_BAD.search(m.group(1)) else None


def start_booking(c, sess, message: str, lang: str, state: dict, treatment_id=None) -> dict:
    """Show the booking form (name, phone, concern, calendar + free times, note). Anything the patient already said is pre-filled."""
    prefill: dict = {"name": "", "phone": "", "concern": "", "treatment_id": None, "treatment_name": None, "locked": False}
    if sess["verified_patient_id"]:
        p = fetch_one(c, "select full_name, phone_normalized from patients where id=%s", (sess["verified_patient_id"],))
        if p:
            prefill.update(name=p["full_name"], phone=p["phone_normalized"], locked=True)
    else:
        prefill["phone"] = extract_phone(message) or ""
        prefill["name"] = _explicit_name(message) or ""
    if treatment_id:
        t = retrieval.get_treatment_full(c, treatment_id)
        if t:
            prefill.update(concern=t["name"], treatment_id=str(t["id"]), treatment_name=t["name"])
    elif message:
        tr = retrieval.search_treatments(c, message)
        if tr["concerns"]:
            prefill["concern"] = ", ".join(tr["concerns"])
        if len(tr["treatments"]) == 1:
            prefill.update(concern=prefill["concern"] or tr["treatments"][0]["name"], treatment_id=str(tr["treatments"][0]["id"]),
                           treatment_name=tr["treatments"][0]["name"])
    if state.get("channel") == "whatsapp":       # no forms on WhatsApp: ask step by step in plain text
        state["bk"] = {"step": None, "name": prefill["name"], "phone": prefill["phone"] or state.get("wa_phone") or "",
                       "concern": prefill["concern"], "treatment_id": prefill["treatment_id"], "date": None}
        return _flow_next(c, lang, state)
    return _reply(i18n.t("form_intro", lang), "booking", lang, form={"type": "booking", "prefill": prefill})


# ----------------------------------------------------------------------------- booking by plain text (WhatsApp)
def _free_times(c, day: date, treatment_id=None) -> tuple[list[dict], int]:
    """Free start times of one day across doctors (first free doctor wins) + how many times are already booked."""
    from .slots import get_day_slots
    dur = None
    if treatment_id:
        r = fetch_one(c, "select default_duration_minutes d from treatments where id=%s", (treatment_id,))
        dur = r["d"] if r else None
    grid: dict = {}
    for d in _doctors(c):
        for s in get_day_slots(c, d["id"], day, dur):
            if s["status"] == "past":
                continue
            if s["start"] not in grid or (grid[s["start"]]["booked"] and s["status"] == "free"):
                grid[s["start"]] = {"doctor_id": str(d["id"]), "start": s["start"], "booked": s["status"] != "free"}
    allv = sorted(grid.values(), key=lambda x: x["start"])
    return [x for x in allv if not x["booked"]], sum(1 for x in allv if x["booked"])


def _flow_next(c, lang: str, state: dict, prefix: str | None = None) -> dict:
    """Ask for whatever the text booking still needs: name -> phone -> day -> time."""
    bk = state["bk"]
    pre = (prefix + "\n\n") if prefix else ""
    hint = "\n" + i18n.t("flow_hint", lang)
    if not bk["name"]:
        bk["step"] = "name"
        return _reply(pre + i18n.t("ask_name", lang) + hint, "booking", lang)
    if not bk["phone"]:
        bk["step"] = "phone"
        return _reply(pre + i18n.t("ask_phone", lang, name=bk["name"]), "booking", lang)
    if not bk["date"]:
        from .slots import calendar_status
        today = today_local()
        cal = calendar_status(c, [d["id"] for d in _doctors(c)], today, today + timedelta(days=21))
        days = [d for d, v in cal.items() if v == "open"][:7]
        if not days:
            state.pop("bk", None)
            return _reply(pre + i18n.t("no_days", lang, phone=_phone(c)), "booking", lang)
        bk["step"], bk["days"] = "date", days
        return _reply(pre + i18n.t("pick_day", lang), "booking", lang,
                      quick_replies=[_chip(_fmt_date(date.fromisoformat(d)), d) for d in days])
    day = date.fromisoformat(bk["date"])
    free, booked_n = _free_times(c, day, bk.get("treatment_id"))
    if not free:
        bk["date"] = None
        return _flow_next(c, lang, state, pre + i18n.t("no_slots_day", lang, date=_fmt_date(day)))
    bk["step"], bk["times"] = "time", free
    text = pre + i18n.t("pick_time", lang, date=_fmt_date(day))
    if booked_n:
        text += "\n" + i18n.t("booked_hidden", lang, n=booked_n)
    chips = [_chip(_fmt_time(s["start"]), s["start"]) for s in free] + [_chip(i18n.t("change_date_chip", lang), "another date")]
    return _reply(text, "booking", lang, quick_replies=chips)


def _pick(m: str, items: list, key=None):
    if re.fullmatch(r"\d{1,2}", m.strip()):
        i = int(m.strip()) - 1
        return items[i] if 0 <= i < len(items) else None
    return next((x for x in items if (key(x) if key else x) == m.strip()), None)


def _booking_flow(c, sess, message: str, lang: str, state: dict) -> dict | None:
    """One step of the plain-text booking. Returns None when the patient clearly asked something else (the flow is
    dropped and the message is answered normally)."""
    bk = state.get("bk")
    if not bk:
        return None
    m = message.strip()
    if STOP_RE.match(m):
        state.pop("bk", None)
        return _reply(i18n.t("booking_cancelled", lang), "booking", lang, quick_replies=i18n.quick_replies(lang))
    other = rule_intent(m) not in ("other", "ack", "greeting", "booking") or m.startswith("menu:")
    step = bk.get("step")
    if step == "name":
        nm = _explicit_name(m) or m
        if NAME_BAD.search(nm) or len(nm) < 2 or len(nm.split()) > 5 or not re.search(r"[A-Za-z؀-ۿ]", nm):
            if other:
                state.pop("bk", None)
                return None
            return _reply(i18n.t("invalid_name", lang), "booking", lang)
        bk["name"] = " ".join(nm.split())
    elif step == "phone":
        p = extract_phone(m) or normalize_phone(m)
        if not p:
            if other:
                state.pop("bk", None)
                return None
            return _reply(i18n.t("invalid_phone", lang), "booking", lang)
        bk["phone"] = p
    elif step == "date":
        picked = _pick(m, bk.get("days") or [])
        d = date.fromisoformat(picked) if picked else parse_date(m, today_local())
        if not d:
            if other:
                state.pop("bk", None)
                return None
            return _flow_next(c, lang, state, i18n.t("invalid_date", lang))
        err = _date_error(c, d, today_local(), lang)
        if err:
            return _flow_next(c, lang, state, err)
        bk["date"] = d.isoformat()
    elif step == "time":
        if CHANGE_DATE_RE.search(m.lower()) or m.lower() == "another date":
            bk["date"] = None
            return _flow_next(c, lang, state)
        s = _pick(m, bk.get("times") or [], key=lambda x: x["start"])
        if not s:
            pref = parse_time_pref(m)
            if pref and pref[0] == "exact":
                s = next((x for x in bk["times"] if x["start"] == pref[1]), None)
        if not s:
            if other:
                state.pop("bk", None)
                return None
            return _flow_next(c, lang, state, i18n.t("pick_invalid", lang))
        try:
            res = _book_core(c, sess["id"], {"name": bk["name"], "phone": bk["phone"], "concern": bk.get("concern"),
                                             "treatment_id": bk.get("treatment_id"), "doctor_id": s["doctor_id"],
                                             "date": bk["date"], "start": s["start"], "note": None})
        except FormError as e:
            if e.status == 409:
                return _flow_next(c, lang, state, str(e))
            state.pop("bk", None)
            return _reply(str(e), "booking", lang)
        state.pop("bk", None)
        return _reply(res["reply"], "booking", lang, booking=res["booking"])
    return _flow_next(c, lang, state)


class FormError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def book_from_form(c, session_id, f: dict) -> dict:
    """The web booking form: book, then log the exchange in the chat history."""
    res = _book_core(c, session_id, f)
    c.execute("insert into chat_messages (session_id, role, content, intent) values (%s,'user',%s,'booking')",
              (session_id, f"[Booking form] {res['_name']}, {f.get('concern') or 'general consultation'}, {res['_when']}"))
    c.execute("insert into chat_messages (session_id, role, content, intent, record_ids) values (%s,'assistant',%s,'booking',%s)",
              (session_id, res["reply"], json.dumps({"appointment_id": res["booking"]["appointment_id"]})))
    return {"reply": res["reply"], "booking": res["booking"]}


def _book_core(c, session_id, f: dict) -> dict:
    """Create the appointment (form or text flow). All checks are server-side; slot availability is
    re-verified under a lock (and by a database constraint), so two patients can never get the same time."""
    sess = fetch_one(c, "select * from chat_sessions where id=%s for update", (session_id,))
    lang = sess["language"] or "en"
    phone = normalize_phone(f["phone"])
    name = " ".join(f["name"].split())
    if not phone:
        raise FormError(i18n.t("invalid_phone", lang))
    if len(name) < 2 or not re.search(r"[A-Za-z\u0600-\u06ff]", name):
        raise FormError(i18n.t("invalid_name", lang))
    day = date.fromisoformat(str(f["date"]))
    bad = _date_error(c, day, today_local(), lang)
    if bad:
        raise FormError(bad)
    tid = f.get("treatment_id")
    if tid and not fetch_one(c, "select 1 from treatments where id=%s and is_active", (tid,)):
        tid = None
    p = fetch_one(c, "select id from patients where phone_normalized=%s", (phone,))
    open_n = 0
    if p:
        open_n = fetch_one(c, """select count(*) n from appointments where patient_id=%s and booking_source='local_chatbot'
                                 and appointment_date >= current_date and status in ('requested','pending_approval','confirmed','rescheduled')""", (p["id"],))["n"]
    from ..config import get_settings
    if open_n >= get_settings().max_open_requests_per_phone:
        raise FormError(i18n.t("too_many_requests", lang, phone=_phone(c)), 429)
    if sess["verified_patient_id"] and (not p or p["id"] != sess["verified_patient_id"]):
        p = fetch_one(c, "select id from patients where id=%s", (sess["verified_patient_id"],))   # verified chats book for themselves only
    was_registered = p is not None
    pid = p["id"] if p else c.execute(
        "insert into patients (full_name, phone, phone_normalized, patient_type) values (%s,%s,%s,'new') returning id", (name, phone, phone)).fetchone()["id"]
    try:
        appt = bk.create_appointment(c, patient_id=pid, doctor_id=f["doctor_id"], day=day, start=f["start"], treatment_id=tid,
                                     concern=(f.get("concern") or "general consultation")[:300], note=(f.get("note") or None),
                                     source="local_chatbot", session_id=session_id)
    except bk.SlotUnavailable:
        raise FormError(i18n.t("slot_taken_short", lang), 409)
    c.execute("update chat_sessions set patient_id=%s where id=%s", (pid, session_id))
    from . import convctl      # a returning (registered) patient moves to Human Only; someone who just registered stays on the AI
    convctl.identify(c, session_id, phone, name, registered=was_registered)
    c.execute("update chat_sessions set last_message_at=now() where id=%s", (session_id,))
    key = "confirm_confirmed" if appt["status"] == "confirmed" else "confirm_pending"
    text = i18n.t(key, lang, date=_fmt_date(day), time=_fmt_time(f["start"]), ref=_ref(appt["id"]), phone=_phone(c))
    return {"reply": text, "_name": name, "_when": f"{_fmt_date(day)} {_fmt_time(f['start'])}",
            "booking": {"appointment_id": str(appt["id"]), "status": appt["status"], "date": day.isoformat(),
                        "start": f["start"], "reference": _ref(appt["id"])}}


def _date_error(c, d: date, today: date, lang: str) -> str | None:
    if d < today:
        return i18n.t("past_date", lang)
    horizon = int(setting(c, "max_booking_days_ahead", 60) or 60)
    if d > today + timedelta(days=horizon):
        return i18n.t("too_far", lang, n=horizon)
    return None


# ----------------------------------------------------------------------------- main entry
class NeedPlan(Exception):
    """The rules could not place the message: the AI must be asked, WITHOUT holding a database connection."""
    def __init__(self, message: str, names: list[str]):
        super().__init__("llm plan needed")
        self.message, self.names = message, names


def _held(sess: dict, gate: dict, user_seq: int, lang: str | None) -> dict:
    """The AI may not answer this message (mode / global switch / staff already replied): nothing is generated or shown."""
    return {"reply": None, "text": "", "intent": "held", "language": lang or sess.get("language") or "en", "quick_replies": [], "slots": [],
            "cards": [], "needs_verification": False, "booking": None, "text_has_prices": False, "form": None, "calendar": None,
            "record_ids": None, "session_id": str(sess["id"]), "verified": bool(sess["verified_patient_id"]),
            "handled_by": "human", "ai_active": False, "mode": gate["mode"], "held_reason": gate["reason"], "user_seq": user_seq}


def process_message(session_id, message: str, channel: str = "web", sender_phone: str | None = None) -> dict:
    """Every patient message goes through the conversation gate (services/convctl.py):
      1. lock the conversation, save the patient's message (it is always kept), ask the gate whether the AI may answer;
      2. if yes, answer from rules/SQL; if the AI (Groq) is needed, the transaction ends WITHOUT holding a connection;
      3. after Groq returns, lock again and ask the gate AGAIN: if staff took over meanwhile, the AI's answer is thrown away.
    So the AI can never talk over a person who took the conversation."""
    from . import convctl
    with conn() as c:
        sess = fetch_one(c, "select * from chat_sessions where id=%s for update", (session_id,))
        if not sess:
            raise LookupError("session not found")
        if sender_phone and normalize_phone(sender_phone):          # WhatsApp later: the number is known from the first message
            convctl.identify(c, session_id, sender_phone)
            sess = fetch_one(c, "select * from chat_sessions where id=%s", (session_id,))
        lang = detect_language(message)
        if (message.startswith("menu:") or re.fullmatch(r"[\d\s:.apm/-]+|\d{4}-\d{2}-\d{2}", message.strip(), re.I)) and sess["language"]:
            lang = sess["language"]
        elif lang == "en" and sess["language"] in ("roman_ur", "ur") and len(message.split()) <= 3 and not re.search(r"[a-z]{4,}.*[a-z]{4,}.*[a-z]{4,}", message.lower()):
            lang = sess["language"]
        elif lang == "en" and sess["language"] and len(message.split()) <= 2:
            lang = sess["language"]
        user_seq = c.execute("insert into chat_messages (session_id, role, content) values (%s,'user',%s) returning seq",
                             (session_id, message)).fetchone()["seq"]
        c.execute("update chat_sessions set last_message_at=now(), language=%s where id=%s", (lang, session_id))
        gate = convctl.gate(c, sess, user_seq)
        if not gate["allowed"]:
            return _held(sess, gate, user_seq, lang)
        try:
            return handle_message(c, session_id, message, channel, sender_phone, sess=sess, lang=lang)
        except NeedPlan as need:
            ask = (need.message, need.names)       # leaving the block commits the saved patient message and returns the connection
    planned = llm.plan_tool(*ask)                                           # Groq: no database connection held
    with conn() as c:
        sess = fetch_one(c, "select * from chat_sessions where id=%s for update", (session_id,))
        gate = convctl.gate(c, sess, user_seq)                              # re-check: a takeover may have happened meanwhile
        if not gate["allowed"]:
            return _held(sess, gate, user_seq, lang)
        return handle_message(c, session_id, message, channel, sender_phone, planned=planned, sess=sess, lang=lang)


def handle_message(c, session_id, message: str, channel: str = "web", sender_phone: str | None = None,
                   planned: tuple | None = None, sess: dict | None = None, lang: str | None = None) -> dict:
    """Builds and saves the AI's reply (the patient's message is already saved by process_message).
    channel='whatsapp' (future adapter): booking is asked step by step in text instead of a form, and the adapter
    should send `text` (the full plain-text reply with numbered options). Patients can always reply with a number."""
    sess = sess or fetch_one(c, "select * from chat_sessions where id=%s for update", (session_id,))
    if not sess:
        raise LookupError("session not found")
    state = sess["state"] or {}
    state["channel"] = channel
    sess["planned"] = planned
    if sender_phone and normalize_phone(sender_phone):
        state["wa_phone"] = normalize_phone(sender_phone)
    lang = lang or sess["language"] or "en"
    try:
        out = _booking_flow(c, sess, message, lang, state)
        if out is None:
            opt = _resolve_option(message, state)          # "2" / typed label of an offered option
            out = _dispatch(c, sess, opt["value"] if opt else message, lang, state)
    except NeedPlan:
        raise
    except Exception:
        import logging
        logging.getLogger("clinicflow.chat").exception("chat error")
        out = _reply(i18n.t("error", lang, phone=_phone(c)), "error", lang)

    if (out.get("record_ids") or {}).get("treatments"):
        state["last_t"] = out["record_ids"]["treatments"]      # remember what we were talking about ("price of forehead?")
    state["opts"] = [{"label": q["label"], "value": q["value"]} for q in out.get("quick_replies") or []]
    out["text"] = channel_text(out, lang)
    c.execute("update chat_sessions set state=%s, language=%s, last_message_at=now() where id=%s", (json.dumps(state), lang, session_id))
    c.execute("insert into chat_messages (session_id, role, content, intent, record_ids) values (%s,'assistant',%s,%s,%s)",
              (session_id, out["reply"], out["intent"], json.dumps(out["record_ids"]) if out.get("record_ids") else None))
    out["session_id"] = str(session_id)
    out["verified"] = bool(sess["verified_patient_id"])
    out["handled_by"], out["ai_active"], out["mode"] = "ai", True, sess["mode"]
    return out


def _dispatch(c, sess, message: str, lang: str, state: dict) -> dict:
    menu = handle_menu(c, sess, message, lang, state)
    if menu:
        return menu
    intent = rule_intent(message)
    phone = _phone(c)
    ctx = state.get("last_t")
    low = message.lower()
    vok = bool(PRICE_RE.search(low) or INFO_Q_RE.search(low) or "?" in low or (ctx and len(low.split()) <= 4))

    if intent == "clinical_advice":
        return _reply(i18n.t("clinical", lang, phone=phone), intent, lang, quick_replies=i18n.quick_replies(lang)[1:2])
    if intent == "greeting":
        return _reply(i18n.t("greet", lang), intent, lang, quick_replies=i18n.quick_replies(lang))
    if intent == "thanks":
        return _reply(i18n.t("thanks", lang), intent, lang)
    if intent == "bye":
        return _reply(i18n.t("bye", lang), intent, lang)
    if intent == "ack":
        return _reply(i18n.t("ack", lang), intent, lang, quick_replies=i18n.quick_replies(lang))
    if intent == "help":
        return menu_root(c, lang, "help")
    if intent == "human":
        return answer_human(c, sess, message, lang)
    if intent == "appointment_status":
        return answer_status(c, sess["id"], lang)
    if intent == "fee":
        return answer_fee(c, lang)
    if intent == "clinic_info":
        return answer_clinic_info(c, lang)
    if intent in ("my_appointments", "my_plan", "change_appointment"):
        return _patient_private(c, sess, intent, message, lang)
    if intent == "booking":
        return start_booking(c, sess, message, lang, state)

    # treatment questions: SQL retrieval first (free), the LLM is only consulted if nothing matched
    tr = retrieval.search_treatments(c, message, ctx, vok)
    if tr["matched_any"] or tr["concerns"]:
        return answer_treatments(c, message, lang, ctx, vok)
    if _catalog_like(low):                       # "what treatments do you have and prices" -> the treatment groups
        return menu_root(c, lang, "catalog_intro")
    # free-text the rules could not place (typos, chatty wording): let the LLM pick a tool BEFORE saying "not found"
    planned = _agent_step(c, sess, message, lang, state)
    if planned:
        return planned
    if PRICE_RE.search(low) or INFO_Q_RE.search(low):
        return _reply(i18n.t("no_match", lang, phone=phone), "treatment_info", lang, quick_replies=i18n.quick_replies(lang))
    return _reply(i18n.t("fallback", lang), "other", lang, quick_replies=i18n.quick_replies(lang))


def _patient_private(c, sess, intent: str, message: str, lang: str) -> dict:
    """Existing-patient data: only for a session whose identity was verified."""
    pid = sess["verified_patient_id"]
    if not pid:
        return _reply(i18n.t("verify_needed", lang), intent, lang, needs_verification=True)
    if intent == "my_appointments":
        return answer_my_appointments(c, pid, lang)
    if intent == "my_plan":
        return answer_my_plan(c, pid, lang)
    p = fetch_one(c, "select full_name from patients where id=%s", (pid,))
    create_notification(c, ntype="staff_task", title="Patient asks to change an appointment",
                        message=f"{p['full_name']} asked via the chatbot: \"{message[:200]}\"", patient_id=pid)
    return _reply(i18n.t("change_requested", lang), intent, lang)


# ----------------------------------------------------------------------------- bounded agent (LLM picks ONE whitelisted tool)
def _agent_step(c, sess, message: str, lang: str, state: dict) -> dict | None:
    """Last resort for messages the rules and SQL could not place. Budgeted per session; the LLM only chooses a tool name +
    short arguments; the backend executes it and renders the reply from the database."""
    from ..config import get_settings
    if llm.mode() != "groq":
        return None
    cap = get_settings().llm_max_calls_per_session
    if time.time() - float(state.get("llm_window", 0)) > 3600:      # the budget renews every hour
        state["llm_window"], state["llm_calls"] = time.time(), 0
    if int(state.get("llm_calls", 0)) >= cap:
        return None
    names = []
    if state.get("last_t"):
        names = [r["name"] for r in fetch_all(c, "select name from treatments where id = any(%s::uuid[])", (state["last_t"],))]
    if sess.get("planned") is None:
        raise NeedPlan(message, names)
    plan, called = sess["planned"]
    if called:
        state["llm_calls"] = int(state.get("llm_calls", 0)) + 1
    if not plan:
        return None
    return run_tool(c, sess, plan["tool"], plan.get("args", {}), message, lang, state)


def run_tool(c, sess, tool: str, args: dict, message: str, lang: str, state: dict) -> dict | None:
    """Whitelisted tools only. Patient-private tools re-check verification here, whatever the model asked for."""
    q = (args.get("query") or args.get("treatment") or args.get("concern") or args.get("category") or "").strip()
    if tool == "show_menu":
        return menu_root(c, lang)
    if tool == "show_category":
        cat = retrieval.find_category(c, q)
        return menu_category(c, cat["id"], lang) if cat else menu_root(c, lang)
    if tool in ("show_treatment", "concern_help"):
        found = retrieval.search_treatments(c, q or message, state.get("last_t"), True)
        if not found["treatments"] and not found["unpriced_treatments"]:
            # the AI understood a concern the clinic's list does not cover: offer the doctor, never invent a treatment
            return _reply(i18n.t("needs_consult", lang, phone=_phone(c)), "treatment_info", lang, quick_replies=i18n.quick_replies(lang))
        return answer_treatments(c, q or message, lang, state.get("last_t"), True)
    if tool == "treatment_details":
        return answer_treatments(c, f"procedure of {q or message}", lang, state.get("last_t"), True)
    if tool == "open_booking_form":
        return start_booking(c, sess, q or message, lang, state)
    if tool == "appointment_status":
        return answer_status(c, sess["id"], lang)
    if tool in ("my_appointments", "my_plan"):
        return _patient_private(c, sess, tool, message, lang)
    if tool == "clinic_info":
        return answer_clinic_info(c, lang)
    if tool == "fee":
        return answer_fee(c, lang)
    if tool == "talk_to_staff":
        return answer_human(c, sess, message, lang)
    if tool == "small_talk":
        return _reply(i18n.t("greet", lang), "greeting", lang, quick_replies=i18n.quick_replies(lang))
    if tool == "medical_question":
        return _reply(i18n.t("clinical", lang, phone=_phone(c)), "clinical_advice", lang, quick_replies=i18n.quick_replies(lang)[1:2])
    return None


# ----------------------------------------------------------------------------- identity (LOCAL TEST MODE)
def verify_session(c, session_id, phone: str, code: str, expected_code: str) -> dict:
    """LOCAL TEST identity check: phone must match a patient AND the test code must match.
    Replace with a real OTP / authenticated portal before any production use."""
    import hmac
    norm = normalize_phone(phone)
    p = fetch_one(c, "select id, full_name from patients where phone_normalized=%s", (norm,)) if norm else None
    if not p or not hmac.compare_digest(code.strip(), expected_code):
        return {"ok": False}
    c.execute("update chat_sessions set verified_patient_id=%s, verified_at=now() where id=%s", (p["id"], session_id))
    from . import convctl
    convctl.identify(c, session_id, norm, p["full_name"], registered=True)
    return {"ok": True, "name": p["full_name"]}
