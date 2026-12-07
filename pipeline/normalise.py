"""Block 2: normalise a message and derive the dedupe key.

The original text is always kept for the output; the normalised text is what we
dedupe on and what is sent to the decision models.
"""
import re
import unicodedata

_LEAD = re.compile(
    r"^(?:please help|pls reply|please reply|urgent|hello sir|hello|hi|hey|sir|bhai|pls|please)"
    r"\b[\s,.!?:;\-]*"
)
_TRAIL = re.compile(r"[\s,.!?:;\-]*\b(?:asap|thanks|thank you|thx|pls|please)\s*$")
_TRAIL_PUNCT = re.compile(r"[\s,.!?:;\-]+$")
_ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍﻿"), None)


def normalise(text: str) -> str:
    raw = unicodedata.normalize("NFKC", text or "").translate(_ZERO_WIDTH)
    t = re.sub(r"\s+", " ", raw).strip().lower()
    prev = None
    while prev != t:
        prev = t
        t = _LEAD.sub("", t, count=1).strip()
        t = _TRAIL.sub("", t).strip()
        t = _TRAIL_PUNCT.sub("", t).strip()
    # Never return an empty key: fall back to the lowercased original.
    return t or re.sub(r"\s+", " ", raw).strip().lower()
