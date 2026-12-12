"""Controlled retrieval layer. Plain SQL over relational tables; NO embeddings, NO vector search.

These are the narrow functions the chatbot may use (the LLM never writes SQL):
  detect_concerns, find_treatments, search_treatments, get_treatment_prices,
  get_treatment_information, list_catalog
Only rows with review_status = 'approved' are ever returned for patient-facing answers.
"""
import difflib
import re

from ..db import cached_all
from .lang import norm_text, norm_text_u, tokens

GENERIC_VARIANT_WORDS = {"growth", "factors", "billion", "the", "of", "and"}
WEAK_VARIANT_WORDS = {"per", "part", "full", "half", "face", "neck", "price", "cost", "rate", "starting"}


def _clean(alias: str) -> str:
    return re.sub("[^a-z0-9\u0600-\u06ff]+", " ", alias.lower())


def _alias_rows(c) -> list[dict]:
    return cached_all(c, """select t.id, t.name, t.display_order, a.alias from treatments t
                            join treatment_aliases a on a.treatment_id = t.id where t.is_active order by t.display_order""")


def detect_concerns(c, text: str) -> list[dict]:
    """Match the patient's words against curated concern aliases (substring, incl. Urdu script)."""
    low = text.lower()
    return [{"id": r["id"], "slug": r["slug"], "name": r["name"]}
            for r in cached_all(c, "select id, slug, name, aliases from concerns order by slug")
            if any(a.lower() in low for a in r["aliases"])]


def find_treatments(c, text: str) -> list[dict]:
    """Match treatment names/aliases as whole words in the normalised message."""
    t = norm_text_u(text)
    if not t:
        return []
    found: dict = {}
    for r in _alias_rows(c):
        a = _clean(r["alias"])
        if len(a) >= 2 and f" {a.strip()} " in f" {t} ":
            found.setdefault(r["id"], {"id": r["id"], "name": r["name"], "display_order": r["display_order"]})
    return list(found.values())


def find_treatments_fuzzy(c, text: str) -> list[dict]:
    """Typo-tolerant name match ('lazer hair remval', 'hydrafacal'): every word of a multi-word alias must be close to a
    word of the message; single-word aliases need 6+ letters and a very close match. Used only when exact matching found nothing."""
    msg = [w for w in norm_text_u(text).split() if w.isascii()]
    if not msg:
        return []
    rows = _alias_rows(c)
    best: dict = {}
    for r in rows:
        words = norm_text_u(r["alias"]).split()
        if not words or not all(w.isascii() for w in words):
            continue
        if len(words) == 1:
            w = words[0]
            ok = len(w) >= 6 and any(difflib.SequenceMatcher(None, w, m).ratio() >= 0.85 for m in msg if len(m) >= 5)
        else:
            ok = all(any(w == m or (len(w) >= 4 and len(m) >= 4 and difflib.SequenceMatcher(None, w, m).ratio() >= 0.75) for m in msg)
                     for w in words)
        if ok:
            score = len(words)
            if r["id"] not in best or best[r["id"]][0] < score:
                best[r["id"]] = (score, {"id": r["id"], "name": r["name"], "display_order": r["display_order"]})
    if not best:
        return []
    top = max(s for s, _ in best.values())          # the most specific alias wins ('laser hair removal' over 'hair removal')
    return sorted([v for s, v in best.values() if s == top], key=lambda x: x["display_order"])


def _approved_prices(c, treatment_ids: list) -> list[dict]:
    if not treatment_ids:
        return []
    return cached_all(
        c,
        """select p.id, p.treatment_id, p.variant_name, p.price_pkr, p.price_type, p.price_note, p.display_order
           from treatment_prices p
           where p.treatment_id = any(%s) and p.is_active and p.review_status = 'approved'
             and (p.effective_from is null or p.effective_from <= current_date)
             and (p.effective_to is null or p.effective_to >= current_date)
           order by p.treatment_id, p.display_order, p.variant_name""",
        (treatment_ids,),
    )


def _close(a: str, b: str) -> bool:
    return a == b or (len(a) >= 5 and len(b) >= 5 and difflib.SequenceMatcher(None, a, b).ratio() >= 0.84)


def _narrow_variants(rows: list[dict], treatment_name: str, message: str) -> list[dict]:
    """If the patient named a specific variant ('lip filler', 'forehead botox'), keep only those."""
    msg_tokens = tokens(message)
    vocab = set().union(*[tokens(r["variant_name"]) for r in rows]) if rows else set()
    msg_tokens |= {v for m in msg_tokens for v in vocab if m != v and _close(m, v)}   # typos: "forhead"
    t_tokens = tokens(treatment_name)
    hit = []
    for r in rows:
        v_tokens = tokens(r["variant_name"]) - t_tokens - GENERIC_VARIANT_WORDS
        if v_tokens and v_tokens <= msg_tokens:
            hit.append(r)
    if hit:
        return hit
    # second pass: a distinctive word of the variant appears in the message ('body peel' -> Body peel (per part))
    for r in rows:
        v_tokens = tokens(r["variant_name"]) - t_tokens - GENERIC_VARIANT_WORDS - WEAK_VARIANT_WORDS
        if v_tokens and (v_tokens & msg_tokens) and not any(x.isdigit() for x in v_tokens):
            hit.append(r)
    return hit or rows


def get_treatment_information(c, treatment_ids: list) -> list[dict]:
    if not treatment_ids:
        return []
    return cached_all(
        c,
        """select treatment_id, information_type, question, answer, source_type
           from treatment_information where treatment_id = any(%s) and review_status = 'approved'
           order by treatment_id, information_type""",
        (treatment_ids,),
    )


def find_by_variant(c, message: str, ctx_ids: list | None = None) -> list[dict]:
    """The patient named only a variant ('price of forehead', 'chin', 'full legs'): find which treatment(s) have it.
    Treatments from the previous turn (ctx_ids) win. Returns [] when it is too ambiguous (> 3 treatments)."""
    msg_t = tokens(message)
    if not msg_t:
        return []
    rows = cached_all(c, """select t.id, t.name, p.variant_name from treatment_prices p join treatments t on t.id = p.treatment_id
                           where t.is_active and p.is_active and p.review_status = 'approved'""")
    found: dict = {}
    for r in rows:
        vt = {x for x in tokens(r["variant_name"]) - tokens(r["name"]) - GENERIC_VARIANT_WORDS - WEAK_VARIANT_WORDS
              if len(x) >= 3 and not x.isdigit()}
        if vt and any(_close(m, v) for m in msg_t for v in vt):
            found[r["id"]] = {"id": r["id"], "name": r["name"]}
    ctx = {str(x) for x in (ctx_ids or [])}
    in_ctx = [v for k, v in found.items() if str(k) in ctx]
    if in_ctx:
        return in_ctx
    return list(found.values()) if 0 < len(found) <= 3 else []


def search_treatments(c, message: str, ctx_ids: list | None = None, variant_ok: bool = False) -> dict:
    """Return everything the answer needs, as structured facts. Prices are exact database values."""
    concerns = detect_concerns(c, message)
    direct = find_treatments(c, message)
    if not direct and not concerns:
        direct = find_treatments_fuzzy(c, message)
    if not direct and not concerns and variant_ok:
        direct = find_by_variant(c, message, ctx_ids)

    # concern -> treatments (approved mappings only), possibly restricted to some variants
    concern_rows = []
    for cn in concerns:
        concern_rows += cached_all(
            c,
            """select tc.treatment_id, tc.variant_names, t.name as treatment_name, t.display_order
               from treatment_concerns tc join treatments t on t.id = tc.treatment_id
               where tc.concern_id = %s and tc.review_status = 'approved' and t.is_active
               order by t.display_order""",
            (cn["id"],),
        )

    ids = list(dict.fromkeys([r["id"] for r in direct] + [r["treatment_id"] for r in concern_rows]))
    names = {r["id"]: r["name"] for r in direct} | {r["treatment_id"]: r["treatment_name"] for r in concern_rows}
    prices = _approved_prices(c, ids)
    by_t: dict = {}
    for p in prices:
        by_t.setdefault(p["treatment_id"], []).append(p)

    direct_ids = {r["id"] for r in direct}
    restrict = {r["treatment_id"]: r["variant_names"] for r in concern_rows if r["variant_names"]}
    treatments, unpriced = [], []
    for tid in ids:
        rows = by_t.get(tid, [])
        if tid in direct_ids:
            rows = _narrow_variants(rows, names[tid], message)
        elif tid in restrict:  # reached only through a concern mapping that lists specific variants
            allowed = set(restrict[tid])
            rows = [r for r in rows if r["variant_name"] in allowed]
        if not rows:
            unpriced.append(names[tid])
            continue
        treatments.append({
            "id": tid,
            "name": names[tid],
            "prices": [{"variant": r["variant_name"], "price_pkr": int(r["price_pkr"]) if r["price_pkr"] is not None else None,
                        "price_type": r["price_type"], "price_note": r["price_note"]} for r in rows],
        })
    info = get_treatment_information(c, [t["id"] for t in treatments])
    for t in treatments:
        t["approved_information"] = [{"type": i["information_type"], "text": i["answer"]} for i in info if i["treatment_id"] == t["id"]]
    return {"concerns": [x["name"] for x in concerns], "concern_slugs": [x["slug"] for x in concerns],
            "treatments": treatments, "unpriced_treatments": unpriced, "matched_any": bool(ids),
            "named_directly": [str(r["id"]) for r in direct]}


def list_catalog(c) -> list[dict]:
    rows = cached_all(
        c,
        """select cat.name as category, t.name as treatment
           from treatments t join treatment_categories cat on cat.id = t.category_id
           where t.is_active and cat.is_active
             and exists (select 1 from treatment_prices p where p.treatment_id = t.id and p.is_active and p.review_status='approved')
           order by cat.display_order, t.display_order""",
    )
    out: dict = {}
    for r in rows:
        out.setdefault(r["category"], []).append(r["treatment"])
    return [{"category": k, "treatments": v} for k, v in out.items()]


# ---------------------------------------------------------------- step-by-step menu: category -> treatment -> prices -> details
def menu_categories(c) -> list[dict]:
    return cached_all(
        c,
        """select cat.id, cat.name from treatment_categories cat
           where cat.is_active and exists (select 1 from treatments t join treatment_prices p on p.treatment_id = t.id
                                           where t.category_id = cat.id and t.is_active and p.is_active and p.review_status = 'approved')
           order by cat.display_order""",
    )


def menu_treatments(c, category_id) -> list[dict]:
    return cached_all(
        c,
        """select t.id, t.name from treatments t
           where t.category_id = %s and t.is_active
             and exists (select 1 from treatment_prices p where p.treatment_id = t.id and p.is_active and p.review_status = 'approved')
           order by t.display_order""",
        (category_id,),
    )


def get_treatment_full(c, treatment_id) -> dict | None:
    """One treatment with ALL approved prices and approved information (for the menu / detail steps)."""
    rows = cached_all(c, """select t.id, t.name, t.category_id, cat.name as category from treatments t
                           left join treatment_categories cat on cat.id = t.category_id where t.id = %s and t.is_active""", (treatment_id,))
    if not rows:
        return None
    t = rows[0]
    prices = _approved_prices(c, [t["id"]])
    info = get_treatment_information(c, [t["id"]])
    t["prices"] = [{"variant": p["variant_name"], "price_pkr": int(p["price_pkr"]) if p["price_pkr"] is not None else None,
                    "price_type": p["price_type"], "price_note": p["price_note"]} for p in prices]
    t["approved_information"] = [{"type": i["information_type"], "text": i["answer"]} for i in info]
    return t


def find_category(c, text: str) -> dict | None:
    t = norm_text(text)
    if not t:
        return None
    for cat in menu_categories(c):
        n = norm_text(cat["name"])
        if n and (n in t or t in n):
            return cat
    return None
