"""Block 6: decision-model voters (Sarvam Prism, Sarvam Clef, SubQ Snap) + a MOCK.

All voters take the same QUESTIONS and return the same VoterOutput. Responses are
cached on disk per (voter, model, questions-version, text) so reruns cost nothing.
API keys come from environment variables and are never written to cache or logs.

Network note: this module only needs the standard library, plus the optional
`sarvamai` SDK (pip install sarvamai) for the Sarvam voters.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import config

CACHE_DIR = Path(os.environ.get("CACHE_DIR", Path(__file__).parent / "cache"))

# Replay mode (--replay): answers come only from saved responses, no keys, no network.
REPLAY = False
USED: set[Path] = set()   # saved responses read this run (for --record-replay)


@dataclass
class VoterOutput:
    voter: str
    model: str
    ok: bool = False
    intent: str | None = None
    conf: float = 0.0
    probs: dict = field(default_factory=dict)   # intent -> probability (may be empty)
    flags: dict = field(default_factory=dict)   # flag name -> probability of yes
    input_tokens: int = 0
    cached: bool = False
    error: str | None = None
    raw: dict = field(default_factory=dict)
    situation: str | None = None                      # reply-library situation id
    sit_probs: dict = field(default_factory=dict)     # situation id -> probability


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def to_plain(x):
    """Turn SDK/pydantic objects into plain dict/list/scalars."""
    if hasattr(x, "model_dump"):
        return to_plain(x.model_dump())
    if hasattr(x, "dict") and callable(x.dict) and not isinstance(x, dict):
        try:
            return to_plain(x.dict())
        except Exception:
            pass
    if isinstance(x, dict):
        return {k: to_plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [to_plain(v) for v in x]
    return x


def _num(x):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def parse_situation(answers: dict) -> tuple[str | None, dict]:
    """The `situation` choice answer: (top situation id, {id: probability})."""
    a = answers.get("situation") or {}
    if not isinstance(a, dict):
        return None, {}
    top = a.get("choice") or a.get("answer") or a.get("top")
    p = a.get("probabilities") or a.get("probs") or {}
    probs = {}
    if isinstance(p, dict):
        probs = {k: float(v) for k, v in p.items() if _num(v) is not None and k in config.LIBRARY}
    if top in config.LIBRARY and top not in probs:
        probs[top] = _num(a.get("confidence")) or 1.0
    return (top if top in config.LIBRARY else None), probs


def parse_answers(answers: dict) -> tuple[str | None, float, dict, dict]:
    """Defensive parser for the System-One answer shapes.

    choice -> {"choice": id, "confidence": f, "probabilities"|"probs": {id: p}}
    noul   -> {"noul": p}  (or a bare number)
    """
    intent, conf, probs = None, 0.0, {}
    a = answers.get("intent") or {}
    if isinstance(a, dict):
        intent = a.get("choice") or a.get("answer") or a.get("top")
        conf = _num(a.get("confidence")) or 0.0
        p = a.get("probabilities") or a.get("probs") or a.get("options") or {}
        if isinstance(p, dict):
            probs = {k: float(v) for k, v in p.items() if _num(v) is not None}
        elif isinstance(p, list):  # [{"id":..., "probability":...}]
            for item in p:
                if isinstance(item, dict):
                    k = item.get("id") or item.get("option") or item.get("choice")
                    v = _num(item.get("probability", item.get("p")))
                    if k is not None and v is not None:
                        probs[k] = v
        if conf == 0.0 and intent in probs:
            conf = probs[intent]
    if intent not in config.INTENTS:
        intent = None
    flags = {}
    for name in config.FLAGS:
        a = answers.get(name)
        v = None
        if isinstance(a, dict):
            v = _num(a.get("noul"))
            if v is None:
                v = _num(a.get("probability", a.get("yes")))
        else:
            v = _num(a)
        if v is not None:
            flags[name] = v
    return intent, conf, probs, flags


class Voter:
    name = "base"
    model = ""

    def _cache_path(self, text: str) -> Path:
        key = hashlib.sha1(f"{self.name}|{self.model}|{config.QUESTIONS_VERSION}|{text}".encode()).hexdigest()
        return CACHE_DIR / self.name / f"{key}.json"

    def call(self, text: str) -> tuple[dict, int]:
        """Return (answers_dict, input_tokens). Implemented by subclasses."""
        raise NotImplementedError

    def run(self, text: str, use_cache: bool = True, retries: int = 3) -> VoterOutput:
        path = self._cache_path(text)
        if (use_cache or REPLAY) and path.exists():
            USED.add(path)
            d = json.loads(path.read_text())
            out = VoterOutput(**{**d, "cached": True})
            return out
        out = VoterOutput(voter=self.name, model=self.model)
        if REPLAY:
            out.error = "not in replay data (rerun with API keys for new messages)"
            return out
        last = None
        for attempt in range(retries):
            try:
                answers, tokens = self.call(text)
                intent, conf, probs, flags = parse_answers(answers)
                out.ok = intent is not None
                out.intent, out.conf, out.probs, out.flags = intent, conf, probs, flags
                out.situation, out.sit_probs = parse_situation(answers)
                out.input_tokens = tokens
                out.raw = answers
                if not out.ok:
                    out.error = "no valid intent in response"
                break
            except Exception as e:  # noqa: BLE001 - we log and retry
                last = f"{type(e).__name__}: {e}"
                if "model" in last.lower() and "not" in last.lower() and "found" in last.lower():
                    break  # retrying a bad model id is pointless
                time.sleep(1.5 * (attempt + 1))
        if not out.ok:
            out.error = out.error or last or "unknown error"
        if out.ok:  # only cache good answers
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(out.__dict__, default=str))
        return out


# ----------------------------------------------------------------------------
# Sarvam (Prism / Clef) via the official SDK -- same call shape as your snippet
# ----------------------------------------------------------------------------
class SarvamVoter(Voter):
    def __init__(self, name: str, model: str):
        self.name, self.model = name, model
        key = os.environ.get("SARVAM_API_KEY")
        if REPLAY:
            return
        if not key:
            raise RuntimeError("SARVAM_API_KEY is not set")
        from sarvamai import SarvamAI  # pip install sarvamai
        self.client = SarvamAI(api_subscription_key=key)

    def call(self, text):
        resp = self.client.decisions.create(
            model=self.model, state=text, questions=config.QUESTIONS
        )
        answers = to_plain(resp.answers)
        usage = to_plain(getattr(resp, "usage", None)) or {}
        return answers, int(usage.get("input_tokens", 0) or 0)


# ----------------------------------------------------------------------------
# SubQ Snap via plain HTTPS (stdlib only)
# ----------------------------------------------------------------------------
class SubqVoter(Voter):
    name = "snap"

    def __init__(self, model: str | None = None):
        self.model = model or config.SUBQ_MODEL
        self.key = os.environ.get("SUBQ_API_KEY")
        if not self.key and not REPLAY:
            raise RuntimeError("SUBQ_API_KEY is not set")

    def call(self, text):
        return self.ask(text, config.QUESTIONS)

    def ask(self, state: str, questions: dict) -> tuple[dict, int]:
        """Any System-One question set (used by the reply check too)."""
        body = json.dumps(
            {"model": self.model, "state": state, "questions": questions}
        ).encode()
        req = urllib.request.Request(
            f"{config.SUBQ_BASE_URL}/systemone",
            data=body,
            method="POST",
            headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                result = json.loads(r.read())
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read()).get("detail", {})
                msg = f"{e.code} {detail.get('error_type')}: {detail.get('message')}"
            except Exception:  # noqa: BLE001
                msg = f"{e.code} {e.reason}"
            raise RuntimeError(msg) from None
        usage = result.get("usage") or {}
        return result["answers"], int(usage.get("input_tokens", 0) or 0)


# ----------------------------------------------------------------------------
# MOCK voter: plumbing test only. NOT evidence of accuracy.
# Uses crude bag-of-words overlap with the intent descriptions (a deliberately
# different method from the keyword rules) plus seeded noise so the vote and
# review paths get exercised without any network.
# ----------------------------------------------------------------------------
class MockVoter(Voter):
    name = "mock"
    model = "mock-bow-v1"

    _STOP = {"the", "a", "an", "or", "and", "of", "to", "is", "in", "on", "for", "my", "me", "i",
             "not", "no", "but", "it", "customer", "asks", "about", "their", "they", "was", "are"}

    def _toks(self, s):
        return {w for w in re.findall(r"[a-z0-9]+", s.lower()) if w not in self._STOP and len(w) > 1}

    def call(self, text):
        import math
        import random

        rnd = random.Random(int(hashlib.sha1(text.encode()).hexdigest(), 16) % 10**9)
        toks = self._toks(text)
        scores = {}
        for k, desc in config.INTENTS.items():
            d = self._toks(desc) | self._toks(k.replace("_", " "))
            scores[k] = len(toks & d) + rnd.random() * 0.8
        exps = {k: math.exp(2.0 * v) for k, v in scores.items()}
        z = sum(exps.values())
        probs = {k: v / z for k, v in exps.items()}
        top = max(probs, key=probs.get)
        flag_words = {
            "opt_out": {"stop", "unsubscribe", "remove", "bhejo"},
            "money_debited": {"debited", "deducted", "gone", "kat", "failed", "pending"},
            "wants_refund": {"refund", "cancel", "return", "mistake"},
            "job_expectation": {"job", "placement", "internship", "companies", "guarantee"},
        }
        answers = {"intent": {"choice": top, "confidence": probs[top], "probabilities": probs}}
        for f, ws in flag_words.items():
            answers[f] = {"noul": 0.92 if toks & ws else 0.06}
        return answers, len(text.split()) + 400


def build_voters(spec: str) -> list[Voter]:
    voters = []
    for item in [s.strip() for s in spec.split(",") if s.strip()]:
        if item == "prism":
            voters.append(SarvamVoter("prism", config.SARVAM_MODEL))
        elif item == "clef":
            voters.append(SarvamVoter("clef", config.CLEF_MODEL))
        elif item == "snap":
            voters.append(SubqVoter())
        elif item == "mock":
            voters.append(MockVoter())
        else:
            raise SystemExit(f"unknown voter '{item}' (use prism, snap, clef, mock)")
    return voters
