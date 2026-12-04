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
    "பாக்ஸ்": "box",
    "பெட்டி": "box",
    "கார்டன்": "carton",
    "பைகள்": "bags",
    "பை": "bag",
    "ஆட்டா": "Atta",
    "ஆசீர்வாத்": "Aashirvaad",
    "டாடா உப்பு": "Tata Salt",
    "உப்பு": "salt",
    "பார்லே ஜி": "Parle G",
    "குறைவு": "shortage",
    "குறைவாக": "shortage",
    "வரவில்லை": "missing delivery",
    "சேதம்": "damaged",
    "சேதமடைந்துள்ளது": "damaged",
    "தவறான": "wrong",
    "இரண்டு முறை": "duplicate",
    "ரெண்டு தடவை": "duplicate",
    "பணம்": "payment",
    "விலை": "price",
    "பில்": "invoice",
    "ரசீது": "receipt",
    "ஸ்ரீ ஸ்டோர்ஸ்": "Sri Stores",
    "ஏபிசி": "ABC Distributors",
    "லட்சுமி": "Lakshmi Super Mart",
    "காவேரி": "Kaveri FMCG Wholesale",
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
    if not found_glosses:
        return text
    return f"{text}\n[Tamil/Tanglish Gloss: {', '.join(found_glosses)}]"
