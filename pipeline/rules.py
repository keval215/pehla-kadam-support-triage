"""Blocks 3 + 4: hard STOP rule and the keyword rule engine (voter A).

Each rule has an id so every decision is traceable. When several intents match,
the highest-priority one wins and the row is marked `ambiguous` so the vote can
treat it with less trust.

Priority (your agreed defaults): stop > payment_failed > refund > job >
certificate > price > login > course_access > app_problem.

Negation guard: a keyword followed by "nahi chahiye" / "not needed" or preceded
by "no" / "don't want" does not count ("job nahi chahiye, bas certificate").
"""
import re
from dataclasses import dataclass, field

# (rule_id, intent, regex) -- evaluated on the NORMALISED text.
RULES = [
    # ---- stop (hard rule) ----
    ("stop.word", "stop_messages", r"\bstop\b"),
    ("stop.unsub", "stop_messages", r"unsubscri|opt[- ]?out|\bdnd\b"),
    ("stop.hinglish", "stop_messages", r"mat bhejo|message (?:mat|band)|band kar(?:o|na|do)\b|remove (?:my )?(?:number|name)|बंद कर"),
    # ---- payment_failed ----
    ("pay.failed", "payment_failed", r"payment (?:failed|fail|pending|stuck|not (?:done|successful))|transaction failed|txn failed|charged (?:twice|double)|double charge"),
    ("pay.debited", "payment_failed", r"(?:amount|money|paisa|paise|rs\.?\s?\d+)\s*(?:got |was |is )?(?:deducted|debited|gone|cut|kat)|paisa kat|amount gone|debited from|deducted from"),
    ("pay.paid_pending", "payment_failed", r"\bpaid\b.*\bpending\b"),
    # ---- refund_request ----
    ("refund.word", "refund_request", r"\brefund|money back|paise wapas|paisa wapas|रिफंड"),
    ("refund.cancel", "refund_request", r"cancel (?:my |the )?order|return my money|bought by mistake|galti se buy"),
    # ---- job_guarantee_question ----
    ("job.word", "job_guarantee_question", r"\bjobs?\b|placement|internship|naukri|compan(?:y|ies) (?:will )?(?:call|contact|hire)|guarantee"),
    # ---- certificate_not_received ----
    ("cert.word", "certificate_not_received", r"certificate|\bcert\b"),
    # ---- price_question ----
    ("price.word", "price_question", r"\bprice|\bcost\b|\bfees?\b|discount|coupon|promo code|\bemi\b|mehenga|mahenga|expensive|kitna|kitne ka"),
    # ---- login_issue ----
    ("login.word", "login_issue", r"\blog ?in\b|logout|log out|\botp\b|password|user not found|reset email|sign ?in"),
    # ---- course_access ----
    ("access.word", "course_access",
     r"course (?:khul|open|nahi khul)|khul nahi raha|module \d+ (?:is )?locked|\blocked\b|"
     r"videos? (?:are |is )?not (?:loading|playing)|audio missing|videos? (?:play|chal) nahi|(?:course|corse|कोर्स) (?:nahi|nhi|nai|नहीं) (?:dikh|दिख)|where (?:do i|can i) find|access"),
    # ---- app_problem ----
    ("app.word", "app_problem",
     r"app (?:crash|band ho|close ho|hang|freez|khud se band)|app (?:keeps )?(?:crashing|closing|freezing)|"
     r"app (?:khul|open) (?:nahi|nhi|nai)|app (?:is )?not opening|app install nahi|app update nahi"),
]
_COMPILED = [(rid, intent, re.compile(rx)) for rid, intent, rx in RULES]

PRIORITY = [
    "stop_messages", "payment_failed", "refund_request", "job_guarantee_question",
    "certificate_not_received", "price_question", "login_issue", "course_access",
    "app_problem", "vague",
]

_NEG_AFTER = re.compile(r"^\W*(?:\w+\W+)?(?:(?:nahi|nhi|nai|mat) (?:chahiye|chaiye|chahie)|not (?:needed|required)|(?:is|are) not (?:needed|required))\b")
_NEG_BEFORE = re.compile(r"(?:\bdon'?t want|\bdont want|\bdon'?t need|\bdont need|\bwithout|\bno need (?:of|for))\W+(?:an? \W*)?$")


def _positive_match(rx, text: str) -> bool:
    """True if rx matches somewhere that is not negated."""
    for m in rx.finditer(text):
        if _NEG_AFTER.search(text[m.end():]) or _NEG_BEFORE.search(text[: m.start()]):
            continue
        return True
    return False


@dataclass
class RuleResult:
    intent: str | None = None
    rule_id: str | None = None
    matched: list = field(default_factory=list)  # all intents that matched
    ambiguous: bool = False
    hard_stop: bool = False


def apply_rules(normalised: str) -> RuleResult:
    hits: dict[str, str] = {}  # intent -> first rule id that matched
    for rid, intent, rx in _COMPILED:
        if intent not in hits and _positive_match(rx, normalised):
            hits[intent] = rid
    if not hits:
        return RuleResult()
    ordered = sorted(hits, key=PRIORITY.index)
    top = ordered[0]
    return RuleResult(
        intent=top,
        rule_id=hits[top],
        matched=ordered,
        ambiguous=len(ordered) > 1,
        hard_stop=(top == "stop_messages"),
    )
