"""Central config: intents, model questions, thresholds, prices.

Nothing secret lives here. API keys are read from environment variables only:
    SARVAM_API_KEY, SUBQ_API_KEY
"""
import hashlib
import json
import os

# --------------------------------------------------------------------------
# The 8 intents from reply_policy.txt + app_problem (added 2026-12-07, has no
# reply template in reply_policy.txt yet) with a "when it applies"
# description. These descriptions go to the decision models as the options of
# a `choice` question, so the wording of the tie-break defaults lives here.
# --------------------------------------------------------------------------
INTENTS = {
    "payment_failed": (
        "Customer paid or tried to pay but the payment failed, is stuck pending, "
        "or money was debited/deducted (UPI etc.) and the course or access did not "
        "arrive. Not when the customer says the payment went through ('payment "
        "ho gaya', 'payment successful') and only the course is missing: that is "
        "course_access."
    ),
    "refund_request": (
        "Customer wants money back: asks for a refund, wants to cancel the order, "
        "says it was bought by mistake or the course was not useful, or asks how "
        "the refund process works."
    ),
    "certificate_not_received": (
        "Customer has finished the course or passed the final test and asks where "
        "their certificate is, or the certificate PDF or download link is missing "
        "or not working."
    ),
    "login_issue": (
        "Customer cannot log in: OTP not arriving, forgot password or no reset "
        "email, 'user not found', or being logged out / stuck in a login loop."
    ),
    "course_access": (
        "Customer has a valid purchase but cannot open or find the course content: "
        "course not opening in the app, a module locked after payment, videos not "
        "loading, audio missing, or asking where their purchased course is. "
        "Includes 'payment ho gaya par course nahi dikh raha' (payment done, "
        "course not showing)."
    ),
    "app_problem": (
        "The app itself misbehaves: it crashes, closes or shuts down by itself "
        "(e.g. 'app band ho jata hai'), freezes, hangs, will not install or update, "
        "or shows an error screen. Not being logged out (that is login_issue) and "
        "not one course or video failing to open (that is course_access)."
    ),
    "vague": (
        "The message does not say what the customer needs: a greeting only, "
        "'ok', emoji only, 'same problem', 'kab tak?', 'koi reply kyu nahi', a "
        "call-back request with no reason, or anything that fits no other option."
    ),
    "price_question": (
        "Customer asks about price or cost: course price, why a course is "
        "expensive, discounts, student discount, discount codes, or EMI."
    ),
    "job_guarantee_question": (
        "Customer asks whether the course gives a job, placement, internship or "
        "guarantee, or whether companies will contact them after the course."
    ),
    "stop_messages": (
        "Customer asks us to stop messaging them: STOP, unsubscribe, remove my "
        "number, do not send messages again."
    ),
}
INTENT_LIST = list(INTENTS)

# reply_policy.txt allows exactly 8 intents in the submission. Internal labels
# outside that set are mapped to the closest allowed one when submitting.
SUBMIT_MAP = {"app_problem": "course_access"}
# internal labels that are never submitted; "vague" is submitted as the best
# guess among the allowed intents (see pipeline.submit_intent)
INTERNAL_ONLY = {"vague"}

# --------------------------------------------------------------------------
# Reply library: one row per situation (reply_library.csv). The decision
# models pick the closest situation with a `choice` question.
# --------------------------------------------------------------------------
import csv as _csv
from pathlib import Path as _Path

LIBRARY_PATH = _Path(os.environ.get("REPLY_LIBRARY", _Path(__file__).parent / "reply_library.csv"))
with open(LIBRARY_PATH, encoding="utf-8", newline="") as _f:
    LIBRARY = {r["situation_id"]: r for r in _csv.DictReader(_f)}
SITUATION_TAU = float(os.environ.get("SITUATION_TAU", "0.40"))  # below this the library match is weak

# Yes/no flags asked alongside the intent. They are used ONLY to settle a
# disagreement between candidate labels that already received votes
# (and opt_out also confirms or overrules the hard STOP rule).
FLAGS = {
    "opt_out": (
        "Does the customer ask to stop receiving messages, unsubscribe, or have "
        "their number removed?"
    ),
    "money_debited": (
        "Does the customer say money was deducted or debited from their account, "
        "or that a payment failed or is stuck pending?"
    ),
    "wants_refund": (
        "Does the customer ask for their money back, to cancel an order, or about "
        "the refund process?"
    ),
    "job_expectation": (
        "Does the customer ask about a job, placement, internship, or companies "
        "contacting them after the course?"
    ),
}

# Two-intent detection: one overall yes/no, plus one "is this topic raised?"
# yes/no per intent, so we can show WHICH labels a two-intent message carries
# and with what confidence. A negated topic ("job nahi chahiye") counts as no.
FLAGS["multi_intent"] = (
    "Is the customer asking about, or reporting, two or more different things "
    "in this one message?"
)
# One line per topic (the full intent descriptions made these 36% of every call).
MENTION_SHORT = {
    "payment_failed": "a payment that failed, is pending, or took money without giving access",
    "refund_request": "wanting money back, cancelling the order, or how refunds work",
    "certificate_not_received": "a missing, broken or wrong certificate",
    "login_issue": "not being able to log in (OTP, password, user not found, logged out)",
    "course_access": "a purchased course, module, video or audio that will not open or play",
    "app_problem": "the app itself crashing, closing by itself or not opening",
    "price_question": "price, cost, discount or EMI",
    "job_guarantee_question": "a job, placement, internship or companies hiring after the course",
    "stop_messages": "asking us to stop messaging or remove their number",
}
assert set(MENTION_SHORT) == set(INTENTS) - {"vague"}
for _k, _topic in MENTION_SHORT.items():
    FLAGS[f"mention_{_k}"] = (
        f"Does the customer raise this topic: {_topic}? "
        "Answer no if they say they do NOT want it ('job nahi chahiye')."
    )
MENTION_PREFIX = "mention_"

QUESTIONS = {
    "intent": {
        "type": "choice",
        "instructions": (
            "Which support intent is this WhatsApp message from a student of an "
            "online course platform? The message may be Hinglish (Hindi written in "
            "English letters) or English. Pick exactly one."
        ),
        "criteria": dict(INTENTS),
    },
}
QUESTIONS["situation"] = {
    "type": "choice",
    "instructions": (
        "Which of these situations best describes this WhatsApp message to an "
        "online course platform's support team? The message may be Hinglish or "
        "English. If it raises two things, pick the situation for the first one."
    ),
    "criteria": {sid: f"[{r['intent']}] {r['when']}" for sid, r in LIBRARY.items()},
}
for _name, _q in FLAGS.items():
    QUESTIONS[_name] = {"type": "noul", "instructions": _q}

# Stable digest of the questions: changing any question invalidates cached responses.
QUESTIONS_VERSION = "q-" + hashlib.sha1(json.dumps(QUESTIONS, sort_keys=True).encode()).hexdigest()[:8]

# --------------------------------------------------------------------------
# Voting thresholds
# --------------------------------------------------------------------------
TAU = float(os.environ.get("TAU", "0.60"))        # min model confidence to count as a vote
FLAG_HIGH = float(os.environ.get("FLAG_HIGH", "0.80"))  # flag probability treated as "yes"
SOLO_TAU = float(os.environ.get("SOLO_TAU", "0.90"))    # one model alone is accepted at/above this
USD_INR = float(os.environ.get("USD_INR", "92"))        # exchange rate for cost estimates

# --------------------------------------------------------------------------
# Models (override with env vars; pin exact versions in the run log)
# --------------------------------------------------------------------------
SARVAM_MODEL = os.environ.get("SARVAM_MODEL", "sarvam-prism")
CLEF_MODEL = os.environ.get("CLEF_MODEL", "clef")
SUBQ_MODEL = os.environ.get("SUBQ_MODEL", "subq-snap-1.3")
SUBQ_BASE_URL = os.environ.get("SUBQ_BASE_URL", "https://api.subq.ai/v1")

# --------------------------------------------------------------------------
# List prices used ONLY for the cost estimate in run_log.json. Re-check them
# on the vendors' pricing pages before quoting.
# --------------------------------------------------------------------------
# Decision models bill input tokens only; output is free (checked 2026-12-07).
PRICE_PER_1M_INPUT = {
    "sarvam-prism": {"currency": "INR", "price": 4.0},
    "subq-snap": {"currency": "USD", "price": 0.04},
}
