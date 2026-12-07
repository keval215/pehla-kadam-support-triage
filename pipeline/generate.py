"""Block 11: Claude Haiku 5.5 drafts a reply when the library match is weak (reply_source = low_match).

Needs: pip install anthropic, and ANTHROPIC_API_KEY in the environment (or an `ant auth login` profile).

Every generated reply must pass, before it replaces the library draft:
  1. code checks   - under 60 words, no emojis, only policy prices (Rs 249 / Rs 1,499),
                     no "instant" refund, no job/placement promise, same language as the customer,
                     no leaked notes about the task ("Customer says ...")
  2. reply check   - SubQ Snap answers "does this reply address everything the customer asked?"
                     (yes-probability >= REPLY_CHECK_TAU)
A failed reply gets one retry that is told what failed; if it still fails, the library draft is kept
and the message is marked for review. STOP replies are never generated.
Generated replies and checks are cached on disk, so reruns cost nothing.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import config
from replies import MAX_WORDS, language

HERE = Path(__file__).parent
CACHE = Path(os.environ.get("CACHE_DIR", HERE / "cache")) / "gen"
POLICY_PATH = Path(os.environ.get("REPLY_POLICY", HERE.parent / "data" / "reply_policy.txt"))
REPLY_CHECK_TAU = float(os.environ.get("REPLY_CHECK_TAU", "0.70"))

# Replay mode (--replay): replies come only from saved responses, no key, no network.
REPLAY = False
USED: set[Path] = set()

CLAUDE_MODEL = "claude-haiku-5-5"

PROMPT_VERSION = "g3"

# USD per 1M tokens (input, output), Anthropic list price for prompts up to 100K tokens.
PRICES = {"claude-haiku-5-5": (0.10, 0.50)}


# ----------------------------------------------------------------------------
# prompt
# ----------------------------------------------------------------------------
def system_prompt() -> str:
    policy = POLICY_PATH.read_text(encoding="utf-8")
    return (
        "You write WhatsApp support replies for Pehla Kadam, an online course platform.\n"
        "Follow this reply policy exactly. Never state a fact, price, timeline or promise that is not "
        "in the policy or in the approved example replies.\n\n"
        f"<policy>\n{policy.strip()}\n</policy>\n\n"
        "Rules for every reply:\n"
        f"- At most 45 words (hard limit {MAX_WORDS}). Polite, no emojis, no greeting line, no signature.\n"
        "- One or two short sentences per topic; do not repeat steps across topics.\n"
        "- Answer every topic listed, in the order given.\n"
        "- Where a topic needs details from the customer, ask for their registered number "
        "(and the course or lesson name if relevant).\n"
        "- Write only the reply text, nothing else. The customer sees your output exactly as written: "
        "no notes, plans, analysis, labels or quotes around it."
    )


def user_prompt(message: str, topics: list[str], lang: str) -> str:
    examples = []
    for intent in topics:
        for sid, r in config.LIBRARY.items():
            if r["intent"] == intent:
                col = "reply_hinglish" if lang == "hi" else "reply_english"
                examples.append(f"- [{sid}] {r[col]}")
    language_rule = ("Hinglish (Hindi written in English letters)" if lang == "hi" else "English")
    return (
        f"<customer_message>\n{message}\n</customer_message>\n\n"
        f"Topics to answer, in this order: {', '.join(topics)}\n"
        f"Reply language: {language_rule}\n\n"
        "Approved example replies for these topics (reuse their facts; adapt the wording to what "
        "the customer actually said):\n" + "\n".join(examples)
    )


# ----------------------------------------------------------------------------
# generators
# ----------------------------------------------------------------------------
class ClaudeGenerator:
    name = "claude"

    def __init__(self):
        self.model = CLAUDE_MODEL
        if REPLAY:
            return
        import anthropic  # pip install anthropic

        self.anthropic = anthropic
        self.client = anthropic.Anthropic()  # ANTHROPIC_API_KEY, or an `ant auth login` profile

    def generate(self, system: str, user: str) -> tuple[str, dict]:
        resp = self.client.messages.create(
            model=self.model,
            max_tokens=1024,                      # room for adaptive thinking + a short reply
            output_config={"effort": "low"},      # short templated replies: low effort is enough
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        if resp.stop_reason == "refusal":
            raise RuntimeError("refusal")
        if resp.stop_reason == "max_tokens":
            raise RuntimeError("hit max_tokens")
        text = "".join(b.text for b in resp.content if b.type == "text").strip()
        usage = {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens}
        return text, usage


def build_generator(name: str):
    if name == "claude":
        return ClaudeGenerator()
    raise SystemExit(f"unknown generator '{name}' (use claude or none)")


# ----------------------------------------------------------------------------
# checks
# ----------------------------------------------------------------------------
_PROMISE = re.compile(
    r"(?:we|hum)\s+(?:will\s+)?(?:guarantee|promise)\s+(?:a\s+|you\s+a\s+)?(?:job|placement|internship)"
    r"|(?:job|placement|internship)\s+(?:is\s+)?guaranteed|job\s+(?:pakka|zaroor)\s+milegi|100%\s*job",
    re.I)


# the model talking about the task instead of to the customer
_META = re.compile(r"\b(?:the customer|customer says|customer is|approved (?:steps|replies|example)|"
                   r"topics?:|reply:|draft:|ask for (?:the|their|a)|drawing on)\b", re.I)


def code_checks(message: str, reply: str) -> list[str]:
    fails = []
    if not reply:
        return ["empty"]
    if len(reply.split()) > MAX_WORDS:
        fails.append(f"{len(reply.split())} words")
    if any(ord(c) > 0x2000 and not ("ऀ" <= c <= "ॿ") for c in reply):
        fails.append("emoji/symbol")
    for price in re.findall(r"rs\.?\s*(\d(?:[\d,]*\d)?)", reply.lower()):
        if price not in {"249", "1,499", "1499"}:
            fails.append(f"price Rs {price}")
    if re.search(r"\binstant", reply, re.I):
        fails.append("instant")
    if _PROMISE.search(reply):
        fails.append("job promise")
    if language(reply) != language(message):
        fails.append("language")
    if _META.search(reply) or "\n\n" in reply.strip():
        fails.append("meta text")
    return fails


REPLY_CHECK_QUESTIONS = {
    "answers_all": {
        "type": "noul",
        "instructions": (
            "The text contains a customer's WhatsApp message and a support reply. Does the reply "
            "address every question or problem the customer raised (it may ask for details "
            "instead of solving it), without contradicting what the customer said?"
        ),
    }
}


def snap_check(snap, message: str, reply: str) -> float | None:
    if snap is None:
        return None
    state = f"CUSTOMER MESSAGE:\n{message}\n\nSUPPORT REPLY:\n{reply}"
    answers, _ = snap.ask(state, REPLY_CHECK_QUESTIONS)
    a = answers.get("answers_all")
    v = a.get("noul") if isinstance(a, dict) else a
    return float(v) if isinstance(v, (int, float)) else None


# ----------------------------------------------------------------------------
# driver
# ----------------------------------------------------------------------------
@dataclass
class GenResult:
    reply: str | None
    source: str                      # llm:<gen> | llm_rejected | not_generated
    check: float | None = None
    fails: list = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    error: str | None = None


def _cache_path(gen, text, topics) -> Path:
    key = hashlib.sha1(json.dumps([PROMPT_VERSION, gen.name, gen.model, text, topics,
                                   config.QUESTIONS_VERSION]).encode()).hexdigest()[:20]
    return CACHE / gen.name / f"{key}.json"


def generate_reply(gen, snap, text: str, topics: list[str], use_cache: bool = True) -> GenResult:
    if "stop_messages" in topics:
        return GenResult(None, "not_generated", error="STOP replies are never generated")
    path = _cache_path(gen, text, topics)
    if (use_cache or REPLAY) and path.exists():
        USED.add(path)
        return GenResult(**json.loads(path.read_text(encoding="utf-8")))
    if REPLAY:
        return GenResult(None, "llm_rejected", error="not in replay data (rerun with API keys)")
    lang = language(text)
    try:
        user = user_prompt(text, topics, lang)
        reply, usage = gen.generate(system_prompt(), user)
        fails = code_checks(text, reply)
        if fails:   # one retry, told what failed
            retry = (f"{user}\n\nYour previous reply failed these checks: {'; '.join(fails)}. "
                     f"Previous reply: {reply}\nRewrite it to pass, at most 45 words.")
            reply, u2 = gen.generate(system_prompt(), retry)
            usage = {k: usage.get(k, 0) + u2.get(k, 0) for k in ("input_tokens", "output_tokens")}
            usage["retried"] = 1
    except Exception as e:  # noqa: BLE001
        return GenResult(None, "llm_rejected", error=f"{type(e).__name__}: {e}")
    fails = code_checks(text, reply)
    check = None
    if not fails:
        try:
            check = snap_check(snap, text, reply)
        except Exception as e:  # noqa: BLE001
            fails.append(f"reply check failed: {e}")
        if check is not None and check < REPLY_CHECK_TAU:
            fails.append(f"answers_all={check:.2f}")
    res = GenResult(reply, "llm_rejected" if fails else f"llm:{gen.name}", check, fails, usage)
    if use_cache:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(res.__dict__, ensure_ascii=False), encoding="utf-8")
    return res
