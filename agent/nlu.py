"""Lightweight NLU for Hinglish / English / Devanagari retailer speech.

Used by the offline rule engine (and as a safety parser in tests). It is
deliberately conservative: when something is ambiguous it reports the
ambiguity instead of guessing, because the dialogue manager must then ask.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .data import Data

# ------------------------------------------------------------ normalisation
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# Devanagari words that browser hi-IN speech recognition typically returns.
_DEV_WORDS = {
    "पैराशूट": "parachute", "पेराशूट": "parachute", "सफोला": "saffola", "सफ़ोला": "saffola", "लिवॉन": "livon",
    "लिवोन": "livon", "निहार": "nihar", "सेट": "set", "वेट": "wet", "गोल्ड": "gold", "एक्टिव": "active",
    "ओट्स": "oats", "मसाला": "masala", "हनी": "honey", "शहद": "honey", "सीरम": "serum", "जेल": "gel",
    "डियो": "deo", "क्रीम": "cream", "हेयर": "hair", "तेल": "oil", "नारियल": "coconut",
    "हां": "haan", "हाँ": "haan", "हा": "haan", "जी": "ji", "नहीं": "nahi", "नही": "nahi", "ठीक": "theek",
    "है": "hai", "और": "aur", "के": "ke", "का": "ka", "की": "ki", "दे": "de", "दो": "do", "दीजिए": "dijiye",
    "दीजिये": "dijiye", "कर": "kar", "भेज": "bhej", "देना": "dena", "बस": "bas", "इतना": "itna", "ही": "hi",
    "पीस": "piece", "पैकेट": "packet", "बोतल": "bottle", "लीटर": "litre", "मिली": "ml", "एमएल": "ml",
    "ग्राम": "g", "किलो": "kg", "डिब्बा": "dabba", "डिब्बे": "dabba", "पेटी": "peti", "बॉक्स": "box",
    "कार्टन": "carton", "दर्जन": "darjan", "आधा": "aadha", "छोटा": "chhota", "छोटी": "chhoti", "बड़ा": "bada",
    "बड़ी": "badi", "पिछली": "pichhli", "बार": "baar", "जितना": "jitna", "उतना": "utna", "थोड़ा": "thoda",
    "ज़्यादा": "zyada", "ज्यादा": "zyada", "कम": "kam", "स्टॉक": "stock", "बाद": "baad", "में": "mein",
    "बजे": "baje", "शाम": "shaam", "कल": "kal", "व्यस्त": "busy", "बिज़ी": "busy", "बिजी": "busy",
    "फोन": "phone", "कॉल": "call", "मत": "mat", "करना": "karna", "करो": "karo", "दोबारा": "dobara",
    "शिकायत": "complaint", "गलत": "galat", "डिस्काउंट": "discount", "छूट": "discount", "स्कीम": "scheme",
    "हटा": "hata", "हटाओ": "hatao", "कैंसल": "cancel", "चाहिए": "chahiye", "कुछ": "kuch",
    "एक": "ek", "तीन": "teen", "चार": "char", "पांच": "paanch", "पाँच": "paanch", "छह": "chhah", "छः": "chhah",
    "सात": "saat", "आठ": "aath", "नौ": "nau", "दस": "das", "ग्यारह": "gyarah", "बारह": "barah",
    "तेरह": "terah", "चौदह": "chaudah", "पंद्रह": "pandrah", "पन्द्रह": "pandrah", "सोलह": "solah",
    "सत्रह": "satrah", "अठारह": "atharah", "उन्नीस": "unnees", "बीस": "bees", "पच्चीस": "pachchees",
    "तीस": "tees", "चालीस": "chaalees", "पचास": "pachaas", "सौ": "sau", "सेल्स": "sales",
    "आदमी": "aadmi", "बात": "baat", "करवाओ": "karwao", "करवा": "karwa",
}

_NUM_WORDS = {
    # English
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
    "eighteen": 18, "nineteen": 19, "twenty": 20, "twentyfive": 25, "thirty": 30, "forty": 40, "fifty": 50,
    "hundred": 100,
    # Hindi (romanised; common spellings)
    "ek": 1, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhah": 6, "chhe": 6, "che": 6,
    "chheh": 6, "saat": 7, "aath": 8, "nau": 9, "das": 10, "gyarah": 11, "gyara": 11, "barah": 12, "bara": 12,
    "terah": 13, "chaudah": 14, "pandrah": 15, "pandra": 15, "solah": 16, "sola": 16, "satrah": 17,
    "atharah": 18, "unnees": 19, "unnis": 19, "bees": 20, "pachchees": 25, "pachees": 25, "pachis": 25,
    "tees": 30, "chaalees": 40, "chalis": 40, "pachaas": 50, "pachas": 50, "sau": 100,
}

_UNIT_WORDS = r"(?:pieces?|pcs?|piece|nag|packets?|packs?|bottles?|sachets?|units?|jars?|tins?|tubes?|dabbe|dabba)"
_BULK_WORDS = r"(?:box(?:es)?|peti|petiyan|cartons?|cases?|khokha|khokhe|crates?|dabba|dabbe)"


def normalise(text: str) -> str:
    t = text.translate(_DEVANAGARI_DIGITS)
    for dev, rom in sorted(_DEV_WORDS.items(), key=lambda kv: -len(kv[0])):
        t = t.replace(dev, f" {rom} ")
    t = t.lower()
    t = t.replace("’", "'")
    t = re.sub(r"(\d+)\s*-\s*(\d+)", r"\1 \2", t)
    t = re.sub(r"[^\w\s.,'/?]", " ", t)
    t = re.sub(r"(\d)\s*(ml|ltr|lt|l|litre|liter|litres|liters|g|gm|gms|gram|grams|kg)\b", r"\1 \2", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def has_devanagari(text: str) -> bool:
    return bool(re.search(r"[ऀ-ॿ]", text))


_HI_MARKERS = {"haan", "nahi", "hai", "hain", "ka", "ke", "ki", "kar", "do", "dijiye", "dena", "bhej", "bhejo",
               "aur", "bas", "kitna", "theek", "ji", "mein", "kya", "abhi", "pichhli", "baar", "wala", "wali",
               "chahiye", "lena", "bhejna", "karo", "hoon", "haanji", "accha", "achha", "baje", "baad", "mat",
               "kal", "zyada", "thoda", "dobara", "bataiye", "boliye", "nahin", "rakh", "lo", "dukaan"}
_EN_MARKERS = {"the", "is", "and", "please", "yes", "no", "want", "need", "send", "order", "can", "you", "i",
               "we", "my", "of", "for", "make", "it", "that", "this", "okay", "sure", "what", "how", "much",
               "give", "me", "speak", "english", "call", "later", "after", "don't", "do", "not", "price", "stock"}


def detect_language(text: str) -> str | None:
    """'hi' or 'en' (None if the utterance is too short to tell)."""
    if has_devanagari(text):
        return "hi"
    words = re.findall(r"[a-z']+", text.lower())
    if "english" in words and any(w in words for w in ("speak", "talk", "in", "mein", "please")):
        return "en"
    if "hindi" in words and any(w in words for w in ("mein", "speak", "talk", "in", "baat")):
        return "hi"
    hi = sum(w in _HI_MARKERS for w in words)
    en = sum(w in _EN_MARKERS and w not in _HI_MARKERS for w in words)
    if hi == en:
        return None
    return "hi" if hi > en else "en"


# ---------------------------------------------------------------- intents
def _any(t: str, patterns: list[str]) -> bool:
    return any(re.search(p, t) for p in patterns)


YES = [r"^(haan|ha|haa|haanji|han|ji|ji haan|yes|yeah|yep|yup|ok|okay|theek hai|thik hai|sure|bilkul|done|"
       r"chalega|kar do|kar dijiye|confirm|correct|sahi|right|go ahead|please do|add kar do|daal do|haan ji)\b",
       r"\b(haan|yes|confirm kar|confirm it|place (the|it|my)? ?order|kar do|kar dijiye|bhej do|theek hai|"
       r"sounds good|that's right|sahi hai|daal do|add (it|that|them)|chalega)\b"]
NO = [r"^(nahi|nahin|na|no|nope|mat|rehne do|rahne do|nah)\b", r"\b(nahi chahiye|no thanks|not now|abhi nahi|"
      r"rehne do|don't add|mat daalo|skip|no need|zaroorat nahi|not needed|not required)\b"]
DONE = [r"\b(bas|that's all|that is all|that's it|nothing else|aur kuch nahi|itna hi|bas itna|bas yahi|"
        r"no more|only this|that will do|enough|order (kar|place|confirm)|place (the )?order|finali[sz]e)\b"]
BUSY = [r"\b(busy|vyast|baad mein|baad me|later|call back|callback|phir se call|kal call|kal phone|"
        r"\d{1,2} ?(baje|pm|am|o'clock)|shaam ko|subah|dopahar)\b"]
DNC = [r"\b(dobara|phir se|again|kabhi)\b.*\b(call|phone)\b.*\b(mat|nahi|na|don't|do not|never)\b",
       r"\b(call|phone)\b.*\b(mat karna|mat karo|mat kijiye|band karo)\b",
       r"\b(don't|do not|never|stop) (call|calling|phone)", r"\bremove my number\b", r"\bdo not disturb\b"]
HUMAN = [r"\b(sales ?(rep|representative|man|wale|aadmi|person)|salesman|human|insaan|real person|"
         r"manager|asli aadmi|kisi aadmi|person se baat|representative)\b",
         r"\b(speak|talk|baat).*(to|with|se).*(someone|person|rep|human|aadmi|insaan|manager)\b"]
COMPLAINT = [r"\b(complaint|shikayat|galat (order|maal|quantity|item|saman|aaya|aya)|wrong (order|quantity|item|product)|"
             r"kam aaya|kam aya|less (quantity|came|delivered)|damaged|toota|tuta|leak|expired|short (supply|delivery)|"
             r"arrived with|nahi aaya|not delivered|late delivery|delivery late)\b"]
DISCOUNT = [r"\b(discount|chhoot|chhut|scheme|margin badha|extra margin|rate kam|kam karo rate|offer do|"
            r"free (piece|goods)|cash ?back|kuch kam|thoda kam kar)\b"]
WRONG_PERSON = [r"\b(wrong number|galat number|not (the )?(shop|store|owner)|ye .* nahi hai|yahan koi|"
                r"this is not|i am not|main nahi hoon|koi .* nahi hai yahan)\b"]
NOT_INTERESTED = [r"\b(order nahi|kuch nahi chahiye|nahi chahiye|not interested|no order|don't want|"
                  r"do not want|need nothing|nothing today|aaj nahi|is baar nahi|zaroorat nahi)\b"]
STOCKED = [r"\b(stock (full|bhara|pada|hai abhi|enough)|stocked up|enough stock|already (have|stocked)|"
           r"maal pada hai|maal bhara)\b"]
COMPETITOR = [r"\b(competitor|dusri company|doosri company|other company|dabur|bajaj|fortune|emami|patanjali|"
              r"vatika|clinic plus|klf|kpl|navratna|hair & care|indulekha|nature fresh|dhara|sundrop)\b"]
REPEAT = [r"\b(repeat|phir se bolo|dobara bolo|kya bola|samjha nahi|didn't get|pardon|sorry\?|what\?|"
          r"say (that )?again|ek baar aur)\b"]
SUGGEST = [r"\b(aap (hi )?bata|aap batao|suggest|recommend|jo (theek|thik) lage|you decide|aap dekh lo|"
           r"jaisa aap|kya lena chahiye|what should i)\b"]
PRICE_Q = [r"\b(price|rate|daam|kitne ka|kitne ki|kya bhav|bhaav|cost|mrp|kitna padega|margin)\b",
           r"\bhow much (is|are|does|for)\b"]
PACK_Q = [r"\b(kaun ?kaun|which (sizes?|packs?)|pack sizes?|kaunse pack|kitne size|sizes? (hai|available))\b"]
STOCK_Q = [r"\b(available hai|available|stock mein hai|milega|mil jayega|in stock)\b.*\?|^(is|kya) .*(available|milega)"]
REMOVE = [r"\b(hata do|hatao|hata dijiye|remove|cancel|nikal do|mat bhejo|delete|drop)\b"]
HOLD_ON = [r"^(ek minute|one minute|hold on|ruko|ruk jao|wait)\b"]


def intents(text: str) -> set[str]:
    t = normalise(text)
    found = set()
    for name, pats in [("dnc", DNC), ("human", HUMAN), ("complaint", COMPLAINT), ("discount", DISCOUNT),
                       ("wrong_person", WRONG_PERSON), ("busy", BUSY), ("not_interested", NOT_INTERESTED),
                       ("stocked", STOCKED), ("competitor", COMPETITOR), ("done", DONE), ("repeat", REPEAT),
                       ("suggest", SUGGEST), ("price_q", PRICE_Q), ("pack_q", PACK_Q), ("stock_q", STOCK_Q),
                       ("remove", REMOVE), ("yes", YES), ("no", NO), ("hold", HOLD_ON)]:
        if _any(t, pats):
            found.add(name)
    if "dnc" in found:
        found.discard("busy")
    return found


def callback_time(text: str) -> str | None:
    t = normalise(text)
    m = re.search(r"(\d{1,2})(?:[:.](\d{2}))? ?(baje|pm|am|o'clock)?( ke baad| after|ke bad)?", t)
    after = re.search(r"\b(after|ke baad|ke bad|baad)\b", t)
    day = "tomorrow" if re.search(r"\b(kal|tomorrow)\b", t) else "today"
    if m and (m.group(3) or after):
        h = int(m.group(1))
        if (m.group(3) in (None, "baje", "o'clock")) and 1 <= h <= 7:
            h += 12  # "5 baje" in a shop context means 5 PM
        if m.group(3) == "pm" and h < 12:
            h += 12
        return f"{day} after {h:02d}:{m.group(2) or '00'}" if after else f"{day} at {h:02d}:{m.group(2) or '00'}"
    for word, slot in (("shaam", "17:00"), ("evening", "17:00"), ("subah", "10:00"), ("morning", "10:00"),
                       ("dopahar", "13:00"), ("afternoon", "13:00")):
        if word in t:
            return f"{day} at {slot}"
    if day == "tomorrow":
        return "tomorrow (preferred window)"
    return None


# --------------------------------------------------------- product lexicon
@dataclass
class Line:
    key: str
    patterns: list[str]
    skus: list[str]


LINES: list[Line] = [
    Line("parachute_jasmine", [r"jasmine", r"advansed jasmine", r"chameli"], ["P004"]),
    Line("parachute_aloe", [r"aloe", r"aloe ?vera"], ["P005"]),
    Line("parachute_cream", [r"hair cream", r"parachute cream", r"cream"], ["P016"]),
    Line("nihar", [r"nihar", r"nihaar"], ["P017", "P018"]),
    Line("saffola_gold", [r"saffola gold", r"\bgold\b"], ["P006", "P007"]),
    Line("saffola_active", [r"saffola active", r"\bactive\b"], ["P008"]),
    Line("masala_oats", [r"masala oats", r"masala"], ["P011"]),
    Line("oats", [r"\boats\b", r"\boat\b"], ["P009", "P010"]),
    Line("honey", [r"honey", r"shahad"], ["P019"]),
    Line("peanut_butter", [r"peanut ?butter", r"\bbutter\b"], ["P020"]),
    Line("livon", [r"livon", r"serum"], ["P012", "P013"]),
    Line("setwet_gel", [r"(set ?wet )?(hair )?gel"], ["P014"]),
    Line("setwet_deo", [r"(set ?wet )?(deo|deodorant|body spray)"], ["P015"]),
    Line("setwet", [r"set ?wet"], ["P014", "P015"]),
    Line("parachute", [r"parachute", r"coconut oil", r"nariyal (ka )?tel", r"coconut"], ["P001", "P002", "P003"]),
    Line("saffola", [r"saffola", r"safola"], ["P006", "P007", "P008", "P009", "P010", "P011", "P019", "P020"]),
]

_PACK_RE = re.compile(r"\b(\d+(?:\.\d+)?|ek|paanch|panch|aadha|half|one|five|do|two)\s*"
                      r"(ml|ltr|lt|l|litre|liter|litres|liters|g|gm|gms|gram|grams|kg|kilo)\b")
_WALA_RE = re.compile(r"\b(\d+)\s*(wala|wali|vala|vali|wale)\b")
_SIZE_WORD_RE = re.compile(r"\b(chhota|chhoti|small|chota|choti|bada|badi|big|large|bara)\b")


def _num(tok: str) -> float | None:
    if re.fullmatch(r"\d+(\.\d+)?", tok):
        return float(tok)
    return {"ek": 1, "one": 1, "paanch": 5, "panch": 5, "five": 5, "aadha": 0.5, "half": 0.5, "do": 2,
            "two": 2}.get(tok)


def _pack_to_canon(n: float, unit: str) -> str:
    unit = unit.lower()
    if unit in ("l", "lt", "ltr", "litre", "liter", "litres", "liters"):
        return "500 ml" if n == 0.5 else f"{int(n)} litre"
    if unit in ("kg", "kilo"):
        return f"{int(n)} kg" if n >= 1 else f"{int(n * 1000)} g"
    if unit == "ml":
        return f"{int(n)} ml"
    return f"{int(n)} g"


@dataclass
class Mention:
    """One product/quantity fragment of an utterance."""
    text: str
    line_skus: list[str] = field(default_factory=list)   # candidates from the product line (before pack filter)
    skus: list[str] = field(default_factory=list)        # candidates after pack filter
    pack: str | None = None
    size_word: str | None = None
    qty: int | None = None
    bulk_unit: str | None = None        # "box" etc. - conversion unknown, must clarify
    vague_qty: bool = False             # "thoda zyada", "a few more"
    same_as_last: bool = False
    relative: int | None = None         # "5 more" / "5 aur"
    litre_qty: bool = False             # "10 litre" of a 1-litre-pack SKU
    own_line: bool = False              # product named in this fragment (vs carried from context)


def _numbers(t: str) -> list[tuple[int, int]]:
    """(position, value) of quantity-like numbers in t."""
    out = []
    for m in re.finditer(r"\b(\d+)\b|\b([a-z]+)\b", t):
        if m.group(1):
            out.append((m.start(), int(m.group(1))))
        else:
            w = m.group(2)
            if w in _NUM_WORDS:
                out.append((m.start(), _NUM_WORDS[w]))
            elif w == "do" and re.search(r"\bdo\s+(" + _UNIT_WORDS + "|" + _BULK_WORDS + r"|darjan|dozen|litre)\b",
                                         t[m.start():]):
                out.append((m.start(), 2))
    return out


def parse_mentions(text: str, data: Data, context_line: list[str] | None = None) -> list[Mention]:
    t = normalise(text)
    chunks = [c.strip() for c in re.split(r"\b(?:aur|and|also|plus|tatha|saath mein)\b|,|;", t) if c.strip()]
    mentions: list[Mention] = []
    carry_line = context_line
    for c in chunks:
        m = Mention(text=c)
        # product line
        for line in LINES:
            if any(re.search(p, c) for p in line.patterns):
                m.line_skus = list(line.skus)
                m.own_line = True
                break
        # pack size (time expressions like "5 baje", "after 5 pm" are not quantities)
        c = re.sub(r"\b\d{1,2}(?:[:.]\d{2})? ?(baje|pm|am|o'clock)\b|\b(after|before) \d{1,2}\b", " ", c)
        work = c
        pk = _PACK_RE.search(c)
        if pk and _num(pk.group(1)) is not None:
            m.pack = _pack_to_canon(_num(pk.group(1)), pk.group(2))
            work = work[:pk.start()] + " " + work[pk.end():]
        else:
            wk = _WALA_RE.search(c)
            if wk:
                n = int(wk.group(1))
                m.pack = f"{n}"  # unit-less, matched loosely below
                work = work[:wk.start()] + " " + work[wk.end():]
        sw = _SIZE_WORD_RE.search(c)
        if sw:
            m.size_word = sw.group(1)
        if not m.line_skus and (m.pack or m.size_word) and carry_line:
            m.line_skus = list(carry_line)
        if m.line_skus:
            carry_line = m.line_skus
        # quantity
        if re.search(r"\b(pichhli baar (jitna|jitne|wala|ki tarah)|same as (last|before)|utna hi|utne hi|"
                     r"last time (wala|jitna|quantity)|same quantity|wahi quantity|jitna pichhli baar)\b", work) \
                and not re.search(r"\b(zyada|more|kam|less|thoda)\b", work):
            m.same_as_last = True
        if re.search(r"\b(thoda|kuch|few|some|a bit|zara) ?(zyada|more|kam|less|aur)?\b", work) and \
                not _numbers(work) and "stock" not in work and "maal" not in work:
            m.vague_qty = True
        if re.search(r"\b(zyada|more|kam|less) than\b|\b(se|se thoda) (zyada|kam)\b", work) and not _numbers(work):
            m.vague_qty = True
        if re.search(_BULK_WORDS, work) and not re.search(r"\b(darjan|dozen)\b", work):
            m.bulk_unit = re.search(_BULK_WORDS, work).group(0)
        nums = _numbers(work)
        if re.search(r"\b(aadha|half) (darjan|dozen)\b", work):
            m.qty = 6
        elif re.search(r"\b(darjan|dozen)\b", work):
            mult = nums[-1][1] if nums else 1
            m.qty = 12 * mult
        elif nums:
            # "10 nahi 15", "15 instead of 10", "10 se 15 kar do" -> the corrected value
            if len(nums) >= 2 and re.search(r"\binstead of\b|\bki jagah\b", work):
                m.qty = nums[0][1]
            else:
                m.qty = nums[-1][1]
            if re.search(r"\b(\d+|[a-z]+) (aur|more|extra|zyada)\b", c) and re.search(r"\b(more|extra|aur bhejo|aur daal)\b", c):
                m.relative = m.qty
        # resolve SKUs
        m.skus = resolve(m, data)
        if (m.line_skus or m.qty is not None or m.same_as_last or m.vague_qty or m.bulk_unit or m.pack
                or m.size_word):
            prev = mentions[-1] if mentions else None
            # "Saffola Gold bhi, 10 litre bhej dena" -> one mention, not a bare brand + a bare quantity
            if (prev and prev.own_line and not m.own_line and prev.qty is None and not prev.pack
                    and not prev.vague_qty and not prev.same_as_last and not prev.bulk_unit):
                mentions.pop()
            # "Parachute 500 ml ka stock kam hai, 8 bhej do" -> quantity belongs to the previous fragment
            elif (prev and not m.own_line and not m.pack and prev.qty is None and not prev.vague_qty
                  and (m.qty is not None or m.bulk_unit) and prev.skus):
                prev.qty, prev.bulk_unit, prev.relative = m.qty, m.bulk_unit or prev.bulk_unit, m.relative
                continue
            mentions.append(m)
    return mentions


def _pack_matches(pack: str, product_pack: str) -> bool:
    if pack.isdigit():  # "500 wala"
        return product_pack.split()[0] == pack
    return pack.replace(" ", "") == product_pack.replace(" ", "").replace("litres", "litre")


def resolve(m: Mention, data: Data) -> list[str]:
    cands = list(m.line_skus)
    if not cands:
        return []
    if m.pack:
        exact = [s for s in cands if _pack_matches(m.pack, data.products[s].pack)]
        if exact:
            return exact
        # "10 litre Saffola Gold": no 10-litre pack exists -> litres are the quantity
        # (README unit rule: Saffola Gold is 1-litre packs; 10 litres = 10 units).
        lm = re.match(r"(\d+) litre", m.pack)
        one_l = [s for s in cands if data.products[s].pack == "1 litre" and "litre pack" in data.products[s].unit]
        if lm and one_l and m.qty is None:
            m.qty = int(lm.group(1))
            m.litre_qty = True
            m.pack = "1 litre"
            return one_l
        return []
    if m.size_word and len(cands) > 1:
        # "small bottle" is ambiguous by design (CS12) - keep all candidates so the agent asks.
        return cands
    return cands
