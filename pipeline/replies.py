"""Block 10: draft replies from the reply library (reply_library.csv). No generative LLM.

How a reply is chosen
  1. The vote gives the final intent (and, for two-intent messages, a second one).
  2. For each intent, take the library situation of THAT intent with the highest
     average probability from the models' `situation` question.
  3. Two intents -> both replies, in the order the customer raised them.
  4. reply_source says how strong the library match was:
       library          situation probability >= SITUATION_TAU
       low_match        weaker match: template used, flagged for the LLM step later
       library_default  no model answer (rules only): first situation of the intent

Policy (reply_policy.txt): STOP is one line and nothing else; payment + refund
is answered with the auto-reversal only (never an instant refund); replies stay
under 60 words, Hinglish if the customer wrote Hinglish, no emojis.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import config
from rules import _COMPILED, _positive_match

MAX_WORDS = 60
JOINER = {"hi": "Saath hi, ", "en": "Also, "}

_HINDI_WORDS = set("""hai hain nahi nhi nai kya kab kaise kyu kyun mera meri mere mujhe hum aap aapka raha rahi
rha rhi gaya gayi gaye kar karo karna karke kiya ho hua hota jata jati bhi aur par lekin ka ki ke ko se mein me
milega milegi chahiye chaiye bata batao bhejo bhejiye paisa paise kat wapas wapis abhi tak bahut zyada baar bas
kitna kitne mat band khul khula dikh koi""".split())

BY_INTENT: dict[str, list[str]] = {}
for _sid, _row in config.LIBRARY.items():
    BY_INTENT.setdefault(_row["intent"], []).append(_sid)


@dataclass
class Draft:
    text: str
    situations: list = field(default_factory=list)   # library ids used, in reply order
    source: str = "library"
    match: float = 0.0                                # weakest situation probability used


def language(text: str) -> str:
    if re.search(r"[ऀ-ॿ]", text):
        return "hi"
    words = re.findall(r"[a-z]+", text.lower())
    hits = sum(w in _HINDI_WORDS for w in words)
    return "hi" if hits >= 1 and hits / max(len(words), 1) >= 0.15 else "en"


def first_position(intent: str, text: str) -> int | None:
    """Where in the message the customer first raises this intent (rule keywords)."""
    pos = None
    for _rid, it, rx in _COMPILED:
        if it != intent:
            continue
        for m in rx.finditer(text):
            if _positive_match(rx, text[m.start():]):
                pos = m.start() if pos is None else min(pos, m.start())
                break
    return pos


def order_topics(text: str, topics: list[str]) -> list[str]:
    located = [(first_position(t, text), i, t) for i, t in enumerate(topics)]
    return [t for p, i, t in sorted(located, key=lambda x: (x[0] is None, x[0] or 0, x[1]))]


def avg_situation_probs(outputs) -> dict:
    acc: dict[str, list[float]] = {}
    for o in outputs or []:
        if getattr(o, "ok", False) and o.sit_probs:
            for k, v in o.sit_probs.items():
                acc.setdefault(k, []).append(v)
    n = sum(1 for o in outputs or [] if getattr(o, "ok", False) and o.sit_probs)
    return {k: sum(v) / n for k, v in acc.items()} if n else {}


def pick_situation(intent: str, sit_probs: dict) -> tuple[str, float | None]:
    options = BY_INTENT.get(intent) or BY_INTENT["vague"]
    if not sit_probs:
        return options[0], None
    best = max(options, key=lambda s: sit_probs.get(s, 0.0))
    return best, sit_probs.get(best, 0.0)


def draft(text: str, primary: str, second: str | None = None, outputs=None) -> Draft:
    lang = language(text)
    col = "reply_hinglish" if lang == "hi" else "reply_english"
    topics = [primary] + ([second] if second and second != primary else [])
    if "stop_messages" in topics:                       # policy 6: one line, nothing else
        topics = ["stop_messages"]
    if {"payment_failed", "refund_request"} <= set(topics):
        topics = ["payment_failed"]                     # policy 1: reversal is the answer
    topics = order_topics(text, topics)

    sp = avg_situation_probs(outputs)
    picks = [pick_situation(t, sp) for t in topics]
    parts = [config.LIBRARY[sid][col] for sid, _ in picks]
    for i in range(1, len(parts)):
        parts[i] = JOINER[lang] + parts[i][0].lower() + parts[i][1:]
    reply = " ".join(parts)
    if len(reply.split()) > MAX_WORDS:                  # policy 7: never over the limit
        picks, reply = picks[:1], parts[0]

    probs = [p for _, p in picks]
    if any(p is None for p in probs):
        source, match = "library_default", 0.0
    else:
        match = min(probs)
        source = "library" if match >= config.SITUATION_TAU else "low_match"
    return Draft(reply, [sid for sid, _ in picks], source, match)
