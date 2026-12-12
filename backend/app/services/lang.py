"""Language detection (English / Urdu script / Roman Urdu) and small text helpers."""
import re

URDU_CHARS = re.compile(r"[؀-ۿ]")
ROMAN_URDU_WORDS = {
    "kya", "hai", "hain", "ka", "ki", "ke", "ko", "mein", "main", "mujhe", "mera", "meri", "mere", "aap", "aapka",
    "aapke", "kitna", "kitni", "kitne", "qeemat", "keemat", "karni", "karna", "karwani", "karwana", "chahiye",
    "chahye", "kal", "aaj", "parson", "nahi", "nahin", "haan", "han", "ji", "shukriya", "baal", "daag", "dagh",
    "nishan", "jhaiyan", "jhurriyan", "lena", "lagwana", "kab", "kahan", "kaun", "aur", "se", "tak", "bhi", "wala",
    "wali", "liye", "sath", "baqi", "baaqi", "kitna", "mujhey", "apka", "apki", "kaisa", "kaise", "theek", "acha",
    "accha", "bata", "batain", "batayein", "bataiye", "milta", "milegi", "hoga", "hogi", "naam", "bukhar",
    "khatam", "karne", "karoon", "karun", "kare", "karen", "karein", "gaya", "gayi", "gayee", "gir", "rahe", "rahi", "raha", "lagenge",
    "lagega", "lagegi", "paise", "paisay", "dhabbe", "dhabba", "daagh", "daane", "chehra", "chehre", "chehray", "jhuriyan", "jhurriyan",
    "jhurian", "masla", "masle", "pareshan", "bohat", "bahut", "zyada", "kam", "tum", "ap", "log", "dete", "deti", "dete", "hamara",
    "hamare", "humein", "hum", "yeh", "ye", "woh", "wo", "kyun", "kyu", "kuch", "koi", "saaf", "gora", "gori", "rang", "dikhta", "lagta",
    "lagti", "lag", "chahta", "chahti", "chahte", "dena", "dijiye", "dein", "dikhao", "dikhayein", "baat", "kaam", "waqt", "din", "raat",
    "subah", "dopahar", "sham", "shaam", "abhi", "pehle", "baad", "kitni", "mehnga", "mehngi", "sasta", "sasti", "kharcha", "hatana",
    "hatwana", "ilaaj", "ilaj", "treatment", "doctor",
}
# words that are ALSO common English never count alone
_COMMON_EN = {"treatment", "doctor", "kam", "din", "lag", "kare", "ye", "hum", "ap", "gir", "ji"}


# Spelling variants people really type (Roman Urdu has no standard spelling). STRONG words are never plain English.
ROMAN_URDU_WORDS |= {
    "kesay", "kaisay", "kese", "kesa", "kaisi", "kesi", "kesey", "ap", "apko", "aapko", "aapse", "apse", "btana", "batana", "bta", "btao",
    "batao", "btaye", "btayen", "bataen", "bataye", "yr", "yar", "yaar", "kia", "kiya", "kitnay", "kitnai", "krna", "krni", "karna",
    "krdo", "kardo", "kar", "dijye", "diye", "dena", "do", "chaiye", "chahiye", "chahiay", "chaye", "mujh", "mjhe", "mjhy", "mujhy",
    "mera", "meri", "hmara", "hamara", "kidhar", "kidr", "kb", "kab", "kyaa", "kyn", "kon", "kaun", "konsa", "konsi", "kaunsa", "kaunsi",
    "wala", "wali", "walay", "wale", "lia", "liye", "ly", "lye", "tk", "tak", "se", "ko", "ka", "ki", "ke", "me", "mein", "mai", "main",
    "hn", "hy", "hay", "hain", "hein", "he", "thk", "theek", "thik", "acha", "achha", "ok", "g", "jee", "nhi", "nai", "nahi", "na",
    "bilkul", "sahi", "galat", "shukria", "shukriya", "mehrbani", "meherbani", "plz", "pls", "jaldi", "abhi", "bad", "baad", "pehly", "pehle",
    "rate", "rates", "paisay", "paise", "rupay", "rupee", "lagen", "lagay", "lagey", "lagta", "lagti", "lgta", "lgti", "hota", "hoti", "hoga",
    "hogi", "hojaye", "hojayega", "ho", "hun", "hon", "hu", "hoon", "tha", "thi", "the", "sakta", "sakti", "sakte", "skta", "skti", "sakein",
}
# words that are ALSO ordinary English (or very short): they only count together with a clearly Urdu word
_WEAK = {"do", "me", "he", "ok", "g", "na", "the", "se", "ko", "ka", "ki", "ke", "bad", "kar", "ho", "hu", "hon", "hy", "ly", "tk", "kb",
         "rate", "rates", "dena", "diye", "kam", "din", "lag", "kare", "ye", "hum", "gir", "ji", "treatment", "doctor", "tha", "thi", "main",
         "mai", "mera", "meri", "sahi", "wala", "wali", "hay", "hain", "hein", "kon", "tak", "liye", "mein", "ap", "yr", "yar", "log", "abhi"}


def detect_language(text: str) -> str:
    """Returns 'ur' (Urdu script), 'roman_ur' (Roman Urdu) or 'en'."""
    if URDU_CHARS.search(text):
        return "ur"
    words = re.findall(r"[a-z]+", text.lower())
    strong = sum(1 for w in words if w in ROMAN_URDU_WORDS and w not in _WEAK)
    weak = sum(1 for w in words if w in ROMAN_URDU_WORDS and w in _WEAK)
    if strong >= 2 or (strong >= 1 and weak >= 1) or (strong == 1 and len(words) <= 5):
        return "roman_ur"
    if weak >= 2 and len(words) <= 4 and not any(w in _ENGLISH_CORE for w in words):
        return "roman_ur"
    return "en"


_ENGLISH_CORE = {"the", "is", "are", "of", "what", "how", "price", "cost", "want", "need", "can", "you", "your", "i", "my", "to", "for", "and", "with"}


LANG_NAMES = {"en": "English", "ur": "Urdu (Urdu script)", "roman_ur": "Roman Urdu (Urdu written in Latin letters)"}


def norm_text(s: str) -> str:
    """Lowercase; every run of non a-z0-9 becomes one space (Urdu script is removed)."""
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def tokens(s: str) -> set[str]:
    return set(norm_text(s).split())


_URDU_DIACRITICS = re.compile("[\u064b-\u065f\u0670\u200c\u200d]")
_URDU_FOLD = str.maketrans({"\u064a": "\u06cc", "\u0649": "\u06cc", "\u06d2": "\u06cc", "\u0643": "\u06a9", "\u0647": "\u06c1", "\u06be": "\u06c1", "\u06d5": "\u06c1"})


def norm_text_u(s: str) -> str:
    """Like norm_text but KEEPS Urdu script (diacritics removed, common letter variants folded) so Urdu
    treatment names can be matched. Used for treatment-alias matching only."""
    s = _URDU_DIACRITICS.sub("", s.lower()).translate(_URDU_FOLD)
    return re.sub(r"[^a-z0-9\u0600-\u06ff]+", " ", s).strip()
