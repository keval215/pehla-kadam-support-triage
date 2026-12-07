"""Blocks 7 + 8: flag consistency check, vote, confidence gate.

Voters: the keyword rules (A) + every decision model that answered with
confidence >= TAU. A model below TAU abstains. No generative LLM is involved.

Statuses
  hard_stop      STOP rule fired AND the models confirm opt_out (or no model answered)
                 If the models clearly say opt_out=no, the STOP vote is dropped and the
                 message is classified normally ("video stop ho gaya"). In between,
                 it goes to review (needs_review, "stop rule unconfirmed").
  auto           all counted voters agree (>= 2 voters), or a single decision model
                 answered with confidence >= SOLO_TAU (the rules abstained)
  flag_resolved  voters disagreed; the yes/no flags picked among the voted labels
  majority       strict majority (>= 2 votes) beat the others
  low_support    only one counted voter -> goes to review
  needs_review   unresolved disagreement or no usable votes -> goes to review
  override       replaced by a row in overrides.csv
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace

import config
from providers import VoterOutput
from rules import RuleResult

REVIEW_STATUSES = {"low_support", "needs_review"}


@dataclass
class Decision:
    intent: str
    status: str
    reason: str
    votes: dict = field(default_factory=dict)   # source -> intent (counted votes only)
    abstained: list = field(default_factory=list)
    flags_avg: dict = field(default_factory=dict)


def avg_flags(outputs: list[VoterOutput]) -> dict:
    acc: dict[str, list[float]] = {}
    for o in outputs:
        if o.ok:
            for k, v in o.flags.items():
                acc.setdefault(k, []).append(v)
    return {k: sum(v) / len(v) for k, v in acc.items()}


def best_guess(rule: RuleResult, outputs: list[VoterOutput], exclude: set | None = None) -> str:
    """Highest summed probability across rules (weight 1) and models."""
    exclude = exclude or set()
    score: Counter = Counter()
    if rule.intent and rule.intent not in exclude:
        score[rule.intent] += 1.0
    for o in outputs:
        if not o.ok:
            continue
        if o.probs:
            for k, p in o.probs.items():
                if k in config.INTENTS and k not in exclude:
                    score[k] += p
        elif o.intent and o.intent not in exclude:
            score[o.intent] += o.conf
    return score.most_common(1)[0][0] if score else "course_access"


def resolve_with_flags(candidates: set[str], flags: dict) -> tuple[str | None, str]:
    """Pick among labels that ALREADY have votes, never introduce a new label."""
    hi = config.FLAG_HIGH
    if "stop_messages" in candidates and flags.get("opt_out", 0) >= hi:
        return "stop_messages", "flag opt_out=yes"
    if "payment_failed" in candidates and flags.get("money_debited", 0) >= hi:
        return "payment_failed", "flag money_debited=yes"
    if "job_guarantee_question" in candidates and flags.get("job_expectation", 0) >= hi:
        return "job_guarantee_question", "flag job_expectation=yes"
    if "refund_request" in candidates and flags.get("wants_refund", 0) >= hi:
        return "refund_request", "flag wants_refund=yes"
    # per-intent "is this topic raised?" answers: if exactly one candidate is
    # clearly raised, pick it; drop candidates the models say are NOT raised
    # (e.g. "job nahi chahiye, bas certificate chahiye").
    mp = config.MENTION_PREFIX
    if all(f"{mp}{c}" in flags for c in candidates):
        strong = [c for c in candidates if flags[f"{mp}{c}"] >= hi]
        if len(strong) == 1:
            return strong[0], f"flag {mp}{strong[0]}=yes"
        alive = [c for c in candidates if flags[f"{mp}{c}"] > 1 - hi]
        if len(alive) == 1:
            return alive[0], "other candidates not raised"
        # the customer asks two things and the voters just picked different ones:
        # not a real disagreement -> primary label by the agreed priority order
        if flags.get("multi_intent", 0) >= 0.5 and all(flags[f"{mp}{c}"] >= 0.5 for c in candidates):
            from rules import PRIORITY
            top = min(candidates, key=PRIORITY.index)
            return top, "two intents, primary by priority"
    # money NOT debited -> a payment_failed vote is likely wrong
    if (
        "payment_failed" in candidates
        and flags.get("money_debited", 1.0) <= 1 - hi
        and len(candidates) == 2
    ):
        other = next(iter(candidates - {"payment_failed"}))
        return other, "flag money_debited=no"
    return None, ""


def decide(rule: RuleResult, outputs: list[VoterOutput], tau: float | None = None) -> Decision:
    tau = config.TAU if tau is None else tau
    flags = avg_flags(outputs)

    note = ""
    if rule.hard_stop:
        opt = flags.get("opt_out")
        if opt is None or opt >= config.FLAG_HIGH:
            why = f"rule {rule.rule_id}" + ("" if opt is None else f" + opt_out={opt:.2f}")
            return Decision("stop_messages", "hard_stop", why,
                            votes={"rules": "stop_messages"}, flags_avg=flags)
        if opt > 1 - config.FLAG_HIGH:
            return Decision("stop_messages", "needs_review",
                            f"stop rule unconfirmed (opt_out={opt:.2f})",
                            votes={"rules": "stop_messages"}, flags_avg=flags)
        # models clearly say this is NOT an opt-out: drop the STOP vote
        rest = rule.matched[1:]
        rule = replace(rule, intent=rest[0] if rest else None, matched=rest,
                       ambiguous=len(rest) > 1, hard_stop=False,
                       rule_id=(rule.rule_id + ">dropped") if rest else None)
        note = f"stop rule overruled (opt_out={opt:.2f}); "

    d = _vote(rule, outputs, tau, flags)
    # a STOP label from the models must also be confirmed by opt_out
    opt = flags.get("opt_out")
    if (d.intent == "stop_messages" and d.status not in ("needs_review", "low_support")
            and opt is not None and opt < config.FLAG_HIGH):
        d.status = "needs_review"
        d.reason = f"stop label not confirmed (opt_out={opt:.2f}); " + d.reason
    if note:
        d.reason = note + d.reason
    return d


def _vote(rule: RuleResult, outputs: list[VoterOutput], tau: float, flags: dict) -> Decision:
    votes: dict[str, str] = {}
    abstained: list[str] = []
    if rule.intent:
        votes["rules"] = rule.intent
    else:
        abstained.append("rules")
    for o in outputs:
        if o.ok and o.conf >= tau:
            votes[o.voter] = o.intent
        else:
            abstained.append(o.voter)

    if not votes:
        return Decision(best_guess(rule, outputs), "needs_review", "no usable votes",
                        votes, abstained, flags)

    tally = Counter(votes.values())
    labels = set(tally)

    if len(labels) == 1:
        label = next(iter(labels))
        if len(votes) >= 2:
            return Decision(label, "auto", f"{len(votes)} voters agree", votes, abstained, flags)
        # one voter only: accept it when it is a decision model that is very sure
        only = next(iter(votes))
        conf = next((o.conf for o in outputs if o.voter == only and o.ok), None)
        if conf is not None and conf >= config.SOLO_TAU:
            return Decision(label, "auto", f"{only} alone, conf {conf:.2f}", votes, abstained, flags)
        return Decision(label, "low_support", f"only {only} voted", votes, abstained, flags)

    picked, why = resolve_with_flags(labels, flags)
    if picked:
        return Decision(picked, "flag_resolved", why, votes, abstained, flags)

    (top, n1), *rest = tally.most_common()
    if n1 >= 2 and (not rest or n1 > rest[0][1]):
        return Decision(top, "majority", f"{n1}/{len(votes)} votes", votes, abstained, flags)

    return Decision(best_guess(rule, outputs), "needs_review", "unresolved disagreement",
                    votes, abstained, flags)
