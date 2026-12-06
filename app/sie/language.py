"""Multilingual detection and Tamil/English normalization helpers."""

from __future__ import annotations

import re

TAMIL_UNICODE_RE = re.compile(r"[\u0B80-\u0BFF]")

TANGLISH_HINTS = {
    "vanakkam",
    "venum",
    "illa",
    "irukku",
    "kurai",
    "kuraivu",
    "panam",
    "koduthom",
    "anupunga",
    "varala",
    "panna",
    "romba",
    "damge",
    "thappu",
    "billu",
    "sarakku",
}

# Common Tamil/Tanglish domain terms mapped to English keywords for downstream matching & extraction
TAMIL_DOMAIN_GLOSSARY = {
    "மேகி": "Maggi",
    "மாகி": "Maggi",
    "பாக்ஸ்": "box",
    "பாக்கேட்": "box",
    "பெட்டி": "box",
    "கார்டன்": "carton",
    "பைகள்": "bags",
    "பை": "bag",
    "ஆட்டா": "Atta",
    "ஆசீர்வாத்": "Aashirvaad",
    "டாட்டாவுப்": "Tata Salt",
    "டாட்டா உப்பு": "Tata Salt",
    "உப்பு": "salt",
    "பார்லே ஜி": "Parle G",
    "பார்லேஜி": "Parle G",
    "பார்லைசி": "Parle G",
    "குறைவு": "shortage",
    "குறைவாக": "shortage",
    "குறைவாருக்கு": "shortage",
    "மாட்டும்தா": "only",
    "மட்டும்தான்": "only",
    "வந்திருக்கு": "delivered",
    "ஆடர்": "ordered",
    "வரவில்லை": "missing delivery",
    "சேதம்": "damaged",
    "சேதமடைந்துள்ளது": "damaged",
    "தவறான": "wrong item",
    "தவறா": "wrong item",
    "தவரா": "wrong item",
    "இரண்டு முறை": "duplicate",
    "ரெண்டு தடவை": "duplicate",
    "பணம்": "payment",
    "விலை": "price",
    "பில்": "invoice",
    "இன்வாயிஸ்": "invoice",
    "ரசீது": "receipt",
    "ஸ்ரீ ஸ்டோர்ஸ்": "Sri Stores",
    "ஏபிசி": "ABC Distributors",
    "லட்சுமி": "Lakshmi Super Mart",
    "காவேரி": "Kaveri FMCG Wholesale",
    "காவெரி": "Kaveri FMCG Wholesale",
    "kuraivu": "shortage",
    "kurai": "shortage",
    "varala": "missing delivery",
    "rendu thadava": "duplicate",
    "panam": "payment",
    "thappu": "wrong",
    "venum": "need",
}


def detect_language(text: str) -> str:
    """Return 'ta' for Tamil/Tanglish inputs, else 'en'."""
    if not text or not text.strip():
        return "en"
    if TAMIL_UNICODE_RE.search(text):
        return "ta"
    tokens = set(re.findall(r"[a-zA-Z]+", text.lower()))
    if len(tokens & TANGLISH_HINTS) >= 1:
        return "ta"
    try:
        from langdetect import detect

        detected = detect(text)
        if detected == "ta":
            return "ta"
    except Exception:
        pass
    return "en"


_TAMIL_SPOKEN_THOUSANDS = ("ஆயிரத்து", "ஆயிரத்தி", "ஆயிரம்", "ஆரைத்தி")
_TAMIL_SPOKEN_TENS = {
    "பத்து": 10,
    "பத்தி": 10,
    "இருபது": 20,
    "இருபத்தி": 20,
    "இருபத்து": 20,
    "முப்பது": 30,
    "முப்பத்தி": 30,
    "முப்பத்து": 30,
    "நாற்பது": 40,
    "நாற்பத்தி": 40,
    "நாற்பத்து": 40,
    "ஐம்பது": 50,
    "ஐம்பத்தி": 50,
    "ஐம்பத்து": 50,
    "அறுபது": 60,
    "அறுபத்தி": 60,
    "அறுபத்து": 60,
    "எழுபது": 70,
    "எழுபத்தி": 70,
    "எழுபத்து": 70,
    "எண்பது": 80,
    "எண்பத்தி": 80,
    "எண்பத்து": 80,
    "தொண்ணூறு": 90,
}
_TAMIL_SPOKEN_UNITS = {
    "ஒன்று": 1,
    "ஒண்ணு": 1,
    "இரண்டு": 2,
    "ரெண்டு": 2,
    "மூன்று": 3,
    "மூணு": 3,
    "நான்கு": 4,
    "நாலு": 4,
    "நாளு": 4,
    "நாளும்": 4,
    "ஐந்து": 5,
    "அஞ்சு": 5,
    "ஆறு": 6,
    "ஏழு": 7,
    "எட்டு": 8,
    "ஒன்பது": 9,
}


def _extract_spoken_tamil_invoice_refs(text: str) -> list[str]:
    """Parse spoken Tamil invoice numbers such as 'இன்வாயிஸ் நம்பர் ஆரைத்தி முப்பது' -> 'INV-1030'."""
    refs: list[str] = []
    pat = re.compile(
        r"(?:இன்வாயிஸ்|பில்|invoice|bill)\s*(?:நம்பர்|எண்|number|no\.?)?\s*"
        r"(ஆயிரத்து|ஆயிரத்தி|ஆயிரம்|ஆரைத்தி)\s+([^\s,.;!?]+)(?:\s+([^\s,.;!?]+))?",
        re.IGNORECASE,
    )
    for m in pat.finditer(text):
        num = 1000
        w2 = m.group(2)
        w3 = m.group(3) or ""
        if w2 in _TAMIL_SPOKEN_TENS:
            num += _TAMIL_SPOKEN_TENS[w2]
            if w3 in _TAMIL_SPOKEN_UNITS:
                num += _TAMIL_SPOKEN_UNITS[w3]
        elif w2 in _TAMIL_SPOKEN_UNITS:
            num += _TAMIL_SPOKEN_UNITS[w2]
        elif w2.isdigit():
            num += int(w2)
        if num > 1000:
            ref = f"INV-{num}"
            if ref not in refs:
                refs.append(ref)
    return refs


def normalize_spoken_tamil_quantities(text: str) -> str:
    """Convert standalone spoken Tamil small quantity words (1-12) into digits for deterministic regex parsing."""
    if not text:
        return ""
    word_map = {
        "ஒன்று": "1",
        "ஒண்ணு": "1",
        "இரண்டு": "2",
        "ரெண்டு": "2",
        "மூன்று": "3",
        "மூணு": "3",
        "நான்கு": "4",
        "நாலு": "4",
        "ஐந்து": "5",
        "அஞ்சு": "5",
        "ஆறு": "6",
        "ஏழு": "7",
        "எட்டு": "8",
        "ஒன்பது": "9",
        "பத்து": "10",
        "பன்னெண்டு": "12",
        "பன்னிரண்டு": "12",
    }
    # Remove spoken thousand invoice number phrase before mapping quantities so '1024' stays separate from qty
    cleaned = re.sub(
        r"(?:ஆயிரத்து|ஆயிரத்தி|ஆயிரம்|ஆரைத்தி)\s+[^\s,.;!?]+(?:\s+[^\s,.;!?]+)?",
        " ",
        text,
    )
    for w, d in word_map.items():
        cleaned = re.sub(rf"(?<!\S){re.escape(w)}(?!\S)", d, cleaned)
    return cleaned


def normalize_tamil_hints(text: str) -> str:
    """Append English glosses for recognized Tamil/Tanglish business terms without losing original text."""
    if not text:
        return ""
    found_glosses: list[str] = []
    lower_text = text.lower()
    for term, gloss in TAMIL_DOMAIN_GLOSSARY.items():
        if term in text or term in lower_text:
            if gloss not in found_glosses:
                found_glosses.append(gloss)
    for ref in _extract_spoken_tamil_invoice_refs(text):
        if ref not in found_glosses:
            found_glosses.append(ref)
    if not found_glosses:
        return text
    return f"{text}\n[Tamil/Tanglish Gloss: {', '.join(found_glosses)}]"
