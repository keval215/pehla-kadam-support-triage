#!/usr/bin/env python3
"""Pehla Kadam support inbox -- classification pipeline (no generative LLM).

    CSV -> normalise -> dedupe -> STOP rule -> keyword rules ┐
                          └-> decision models (Prism/Snap) ──┤-> vote -> overrides
                                                              └-> results, review queue, report

Usage
    export SARVAM_API_KEY=...   SUBQ_API_KEY=...        # never commit these
    python pipeline.py --input ../data/support_messages_200.csv --voters prism,snap
    python pipeline.py --voters none          # rules only (no network)
    python pipeline.py --voters mock          # plumbing test, NOT accuracy evidence

Outputs (in --out, default ./out)
    results.csv              one row per message with the decision and its trail
    submission_intents.csv   message_id,intent,draft_reply (draft filled later)
    review_queue.csv         unique texts the vote could not settle
    report.md                accuracy vs gold, voter agreement, tau sweep
    run_log.json             models, versions, tokens, estimated cost
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import config
import providers
from normalise import normalise
import generate
from replies import draft
from rules import apply_rules
from vote import REVIEW_STATUSES, Decision, best_guess, decide

HERE = Path(__file__).parent
REPLAY_DIR = HERE.parent / "replay_data"


def read_csv(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path, rows, fields):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def topics(d: Decision) -> tuple[bool, list[tuple[str, float]]]:
    """(two_intents?, [(intent, confidence), ...] raised in the message, highest first).

    Confidence = average of the models' "is this topic raised?" yes-probability.
    Two intents = models say multi_intent=yes AND at least two topics score >= 0.5.
    """
    mp = config.MENTION_PREFIX
    raised = sorted(((k[len(mp):], v) for k, v in d.flags_avg.items()
                     if k.startswith(mp) and v >= 0.5 and k[len(mp):] not in config.INTERNAL_ONLY),
                    key=lambda kv: -kv[1])
    multi = d.flags_avg.get("multi_intent", 0.0) >= 0.5 and len(raised) >= 2
    return multi, raised


def load_overrides(path: Path) -> dict:
    if not path.exists():
        return {}
    out = {}
    for r in read_csv(path):
        t, i = (r.get("normalised_text") or "").strip(), (r.get("intent") or "").strip()
        if t and i:
            if i not in config.INTENTS:
                sys.exit(f"overrides.csv: '{i}' is not one of the 8 intents")
            out[t] = (i, r.get("reason", ""))
    return out


def load_gold(path: Path) -> dict:
    return {r["normalised_text"]: r["intent"] for r in read_csv(path)} if path.exists() else {}


def pct(n, d):
    return f"{100 * n / d:.1f}%" if d else "n/a"


# ----------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", default=str(HERE.parent / "data" / "support_messages_200.csv"))
    ap.add_argument("--out", default=str(HERE.parent / "outputs" / "latest"))
    ap.add_argument("--voters", default="snap", help="comma list: prism,snap,clef,mock or 'none'")
    ap.add_argument("--gold", default=str(HERE / "gold_templates.csv"))
    ap.add_argument("--overrides", default=str(HERE / "overrides.csv"))
    ap.add_argument("--tau", type=float, default=config.TAU)
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0, help="only first N rows (debug)")
    ap.add_argument("--generator", default="claude",
                    help="reply drafting for weak library matches: claude (Haiku 5.5) | none")
    ap.add_argument("--replay", action="store_true",
                    help="no keys, no network: use the saved API responses in replay_data/")
    ap.add_argument("--record-replay", default="",
                    help="copy the saved responses this run used into DIR (to refresh replay_data/)")
    args = ap.parse_args()
    if args.replay:
        providers.REPLAY = generate.REPLAY = True
        providers.CACHE_DIR = REPLAY_DIR
        generate.CACHE = REPLAY_DIR / "gen"
        print(f"replay mode: saved responses from {REPLAY_DIR.name}/, no API calls")

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    # ---- 1. ingest -----------------------------------------------------------
    rows = read_csv(args.input)
    if args.limit:
        rows = rows[: args.limit]
    for need in ("message_id", "message"):
        if rows and need not in rows[0]:
            sys.exit(f"input CSV is missing column '{need}'")
    if len({r["message_id"] for r in rows}) != len(rows):
        sys.exit("duplicate message_id in input")

    # ---- 2. normalise + dedupe ----------------------------------------------
    for r in rows:
        r["normalised"] = normalise(r["message"])
    uniques = sorted({r["normalised"] for r in rows})
    print(f"{len(rows)} messages -> {len(uniques)} unique texts")

    # ---- 3/4. rules -----------------------------------------------------------
    rule_by_text = {t: apply_rules(t) for t in uniques}

    # ---- 6. decision models ---------------------------------------------------
    voters = [] if args.voters.strip() == "none" else providers.build_voters(args.voters)
    outputs: dict[str, list] = {t: [] for t in uniques}
    t0 = time.time()
    if voters:
        jobs = [(v, t) for t in uniques for v in voters]

        def run(job):
            v, t = job
            return t, v.run(t, use_cache=not args.no_cache)

        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            for t, o in ex.map(run, jobs):
                outputs[t].append(o)
        errs = Counter((o.voter, o.error) for os_ in outputs.values() for o in os_ if not o.ok)
        for (voter, err), n in errs.items():
            print(f"  ! {voter}: {n} failed -> {err}", file=sys.stderr)
    print(f"voters done in {time.time() - t0:.1f}s")

    # ---- 7/8/9. vote + overrides ----------------------------------------------
    overrides = load_overrides(Path(args.overrides))
    decisions: dict[str, Decision] = {}
    for t in uniques:
        d = decide(rule_by_text[t], outputs[t], tau=args.tau)
        if t in overrides:
            i, why = overrides[t]
            d = Decision(i, "override", why or "manual override", d.votes, d.abstained, d.flags_avg)
        decisions[t] = d

    # ---- outputs ----------------------------------------------------------------
    voter_names = [v.name for v in voters]
    res_rows = []
    for r in rows:
        t = r["normalised"]
        d, rr = decisions[t], rule_by_text[t]
        row = {
            "message_id": r["message_id"], "received_at": r.get("received_at", ""),
            "message": r["message"], "normalised": t, "intent": d.intent,
            "status": d.status, "reason": d.reason, "rule_id": rr.rule_id or "",
            "rule_intent": rr.intent or "", "rule_ambiguous": int(rr.ambiguous),
        }
        for o in outputs[t]:
            row[f"{o.voter}_intent"] = o.intent or ""
            row[f"{o.voter}_conf"] = f"{o.conf:.3f}" if o.ok else ""
        for k, v in d.flags_avg.items():
            row[f"flag_{k}"] = f"{v:.2f}"
        multi, raised = topics(d)
        others = [(k, v) for k, v in raised if k != d.intent]
        row["two_intents"] = "yes" if multi else ("no" if d.flags_avg else "")
        row["topics_raised"] = "; ".join(f"{k} {v:.2f}" for k, v in raised)
        row["second_intent"] = others[0][0] if multi and others else ""
        row["second_conf"] = f"{others[0][1]:.2f}" if multi and others else ""
        dr = draft(t, d.intent, row["second_intent"] or None, outputs[t])
        sub = d.intent
        if sub in config.INTERNAL_ONLY:   # e.g. vague -> best guess among submittable intents
            # never fall back to stop_messages: a vague message must not unsubscribe anyone
            sub = best_guess(rr, outputs[t], exclude=config.INTERNAL_ONLY | {"stop_messages"})
        row["submit_intent"] = config.SUBMIT_MAP.get(sub, sub)
        row["draft_reply"] = dr.text
        row["reply_situations"] = " > ".join(dr.situations)
        row["reply_source"] = dr.source
        row["reply_match"] = f"{dr.match:.2f}"
        res_rows.append(row)
    # ---- 11. LLM fallback for weak library matches -------------------------------
    gen_log = {"generator": args.generator, "calls": 0, "accepted": 0, "rejected": 0,
               "input_tokens": 0, "output_tokens": 0}
    for r in res_rows:
        r.update({"reply_check": "", "reply_fails": "", "reply_review": ""})
    if args.generator != "none":
        gen = generate.build_generator(args.generator)
        snap = next((v for v in voters if v.name == "snap"), None)
        if snap is None and os.environ.get("SUBQ_API_KEY"):
            snap = providers.SubqVoter()
        by_text = defaultdict(list)
        for r in res_rows:
            by_text[r["normalised"]].append(r)
        for t, rs in by_text.items():
            if rs[0]["reply_source"] != "low_match":
                continue
            gen_topics = [config.LIBRARY[sid]["intent"] for sid in rs[0]["reply_situations"].split(" > ")]
            g = generate.generate_reply(gen, snap, t, gen_topics)
            if g.source == "not_generated":
                continue
            gen_log["calls"] += 1
            gen_log["input_tokens"] += g.usage.get("input_tokens", 0)
            gen_log["output_tokens"] += g.usage.get("output_tokens", 0)
            gen_log["accepted" if g.source.startswith("llm:") else "rejected"] += 1
            for r in rs:
                r["reply_check"] = "" if g.check is None else f"{g.check:.2f}"
                r["reply_fails"] = "; ".join(g.fails) or (g.error or "")
                if g.source.startswith("llm:"):
                    r["draft_reply"], r["reply_source"] = g.reply, g.source
                else:
                    r["reply_source"], r["reply_review"] = "llm_rejected", "yes"
        gp = generate.PRICES.get(getattr(gen, "model", ""), None)
        if gp:
            usd = (gen_log["input_tokens"] * gp[0] + gen_log["output_tokens"] * gp[1]) / 1e6
            gen_log["estimated_cost_usd"] = round(usd, 6)
            gen_log["estimated_cost_inr"] = round(usd * config.USD_INR, 4)
            if gen_log["calls"]:
                gen_log["inr_per_generated_reply"] = round(usd * config.USD_INR / gen_log["calls"], 5)
        gen_log["model"] = getattr(gen, "model", "")
        print(f"generator {args.generator}: {gen_log['calls']} calls, "
              f"{gen_log['accepted']} accepted, {gen_log['rejected']} rejected")

    fields = (["message_id", "received_at", "message", "normalised", "intent", "status", "reason",
               "rule_id", "rule_intent", "rule_ambiguous",
               "two_intents", "second_intent", "second_conf", "topics_raised",
               "submit_intent", "draft_reply", "reply_situations", "reply_source", "reply_match",
               "reply_check", "reply_fails", "reply_review"]
              + [f"{n}_{s}" for n in voter_names for s in ("intent", "conf")]
              + [f"flag_{k}" for k in config.FLAGS])
    write_csv(out_dir / "results.csv", res_rows, fields)
    write_csv(out_dir / "submission_intents.csv",
              [{"message_id": r["message_id"], "intent": r["submit_intent"], "draft_reply": r["draft_reply"]}
               for r in res_rows],
              ["message_id", "intent", "draft_reply"])

    review = []
    for t in uniques:
        d = decisions[t]
        if d.status in REVIEW_STATUSES:
            review.append({
                "normalised_text": t, "n_messages": sum(1 for r in rows if r["normalised"] == t),
                "best_guess": d.intent, "status": d.status, "reason": d.reason,
                "votes": json.dumps(d.votes), "abstained": ",".join(d.abstained),
            })
    write_csv(out_dir / "review_queue.csv", review,
              ["normalised_text", "n_messages", "best_guess", "status", "reason", "votes", "abstained"])

    # ---- report -------------------------------------------------------------------
    gold = load_gold(Path(args.gold))
    counts = Counter(t for t in (r["normalised"] for r in rows))
    L = []
    if "mock" in voter_names:
        L += ["> **MOCK VOTER IN USE. Plumbing test only; the model numbers below are NOT evidence of accuracy.**", ""]
    L += [f"# Run report", "",
          f"- messages: {len(rows)}, unique texts: {len(uniques)}",
          f"- voters: {', '.join(f'{v.name} ({v.model})' for v in voters) or 'none (rules only)'}",
          f"- tau (min model confidence): {args.tau}, flag-high: {config.FLAG_HIGH}",
          f"- questions version: {config.QUESTIONS_VERSION}", ""]

    st = Counter()
    for t in uniques:
        st[decisions[t].status] += counts[t]
    L += ["## Decision status (messages)", "", "| status | messages |", "|---|---|"]
    L += [f"| {k} | {v} |" for k, v in st.most_common()] + [""]

    src = Counter()
    for r in res_rows:
        src[r["reply_source"]] += 1
    L += ["## Reply drafts (messages)", "",
          f"library = situation match >= {config.SITUATION_TAU}; low_match = weaker match "
          "(candidate for the LLM step); library_default = no model answer.", "",
          "| source | messages |", "|---|---|"]
    L += [f"| {k} | {v} |" for k, v in src.most_common()] + [""]

    multis = [(t, topics(decisions[t])) for t in uniques]
    multis = [(t, r) for t, (m, r) in multis if m]
    L += ["## Messages asking two (or more) things", "",
          "Confidence = models' average yes-probability that the topic is raised. "
          "The final label follows the vote; the other topic still needs an answer in the reply.", ""]
    if multis:
        L += ["| text | msgs | final label | topics raised (confidence) | multi_intent |", "|---|---|---|---|---|"]
        L += [f"| {t} | {counts[t]} | {decisions[t].intent} | "
              + ", ".join(f"{k} {v:.2f}" for k, v in r)
              + f" | {decisions[t].flags_avg.get('multi_intent', 0):.2f} |" for t, r in multis]
    else:
        L += ["None detected."]
    L += [""]

    if gold:
        unk = [t for t in uniques if t not in gold]
        if unk:
            L += [f"**{len(unk)} unique texts have no gold label** (excluded from accuracy): "
                  + "; ".join(unk[:5]) + (" ..." if len(unk) > 5 else ""), ""]
        scored = [t for t in uniques if t in gold]
        nmsg = sum(counts[t] for t in scored)

        def acc(pred_fn, require=None):
            ok = n = okm = nm = 0
            for t in scored:
                p = pred_fn(t)
                if p is None:
                    continue
                n += 1; nm += counts[t]
                if p == gold[t]:
                    ok += 1; okm += counts[t]
            return ok, n, okm, nm

        L += ["## Accuracy vs hand-labelled gold (unique texts / message-weighted)", "",
              "Gold = labels written by hand from your agreed defaults (not the grader's labels). "
              "The keyword rules were written while looking at this data, so their score is NOT independent.", "",
              "| source | answered | correct (texts) | correct (messages) |", "|---|---|---|---|"]
        ok, n, okm, nm = acc(lambda t: rule_by_text[t].intent)
        L.append(f"| keyword rules | {n}/{len(scored)} | {pct(ok, n)} | {pct(okm, nm)} |")
        for v in voters:
            def pv(t, v=v):
                o = next((o for o in outputs[t] if o.voter == v.name), None)
                return o.intent if o and o.ok else None
            ok, n, okm, nm = acc(pv)
            L.append(f"| {v.name} (all answers) | {n}/{len(scored)} | {pct(ok, n)} | {pct(okm, nm)} |")
            def pvt(t, v=v):
                o = next((o for o in outputs[t] if o.voter == v.name), None)
                return o.intent if o and o.ok and o.conf >= args.tau else None
            ok, n, okm, nm = acc(pvt)
            L.append(f"| {v.name} (conf >= tau) | {n}/{len(scored)} | {pct(ok, n)} | {pct(okm, nm)} |")
        ok, n, okm, nm = acc(lambda t: decisions[t].intent)
        L.append(f"| **final decision (incl. overrides)** | {n}/{len(scored)} | {pct(ok, n)} | {pct(okm, nm)} |")
        pre = lambda t: decide(rule_by_text[t], outputs[t], tau=args.tau).intent
        ok, n, okm, nm = acc(pre)
        L.append(f"| final decision before overrides | {n}/{len(scored)} | {pct(ok, n)} | {pct(okm, nm)} |")
        L.append("")

        wrong = [t for t in scored if decisions[t].intent != gold[t]]
        if wrong:
            L += ["### Final decisions that disagree with gold", "", "| text | final | gold | status |", "|---|---|---|---|"]
            L += [f"| {t} | {decisions[t].intent} | {gold[t]} | {decisions[t].status} |" for t in wrong] + [""]

        if voters:
            L += ["## Confidence sweep (accept = not sent to review)", "",
                  "| tau | accepted msgs | accuracy of accepted | to review |", "|---|---|---|---|"]
            for tau in (0.5, 0.6, 0.7, 0.8, 0.9):
                a_ok = a_n = rv = 0
                for t in scored:
                    d = decide(rule_by_text[t], outputs[t], tau=tau)
                    if d.status in REVIEW_STATUSES:
                        rv += counts[t]
                    else:
                        a_n += counts[t]
                        a_ok += counts[t] if d.intent == gold[t] else 0
                L.append(f"| {tau} | {a_n} | {pct(a_ok, a_n)} | {rv} |")
            L.append("")

    srcs = ["rules"] + voter_names
    pred = {"rules": lambda t: rule_by_text[t].intent}
    for n in voter_names:
        pred[n] = (lambda t, n=n: next((o.intent for o in outputs[t] if o.voter == n and o.ok), None))
    L += ["## Pairwise agreement between voters (unique texts where both answered)", "",
          "| pair | agree | of |", "|---|---|---|"]
    for i, a in enumerate(srcs):
        for b in srcs[i + 1:]:
            both = [t for t in uniques if pred[a](t) and pred[b](t)]
            ag = sum(pred[a](t) == pred[b](t) for t in both)
            L.append(f"| {a} vs {b} | {pct(ag, len(both))} | {len(both)} |")
    L.append("")

    dis = [t for t in uniques if len({pred[s](t) for s in srcs if pred[s](t)}) > 1]
    if dis:
        L += ["## Disagreement log (any voters differ)", "", "| text | voters | final | status | reason |", "|---|---|---|---|---|"]
        for t in dis:
            vs = ", ".join(f"{s}={pred[s](t)}" for s in srcs if pred[s](t))
            d = decisions[t]
            L.append(f"| {t} | {vs} | {d.intent} | {d.status} | {d.reason} |")
        L.append("")
    (out_dir / "report.md").write_text("\n".join(L), encoding="utf-8")

    # ---- run log ----------------------------------------------------------------
    tokens = defaultdict(int)
    calls = Counter()
    for t in uniques:
        for o in outputs[t]:
            if o.ok:
                tokens[o.voter] += o.input_tokens
                calls[o.voter] += 1
    cost = {}
    for v in voters:
        key = "sarvam-prism" if v.name in ("prism", "clef") else ("subq-snap" if v.name == "snap" else None)
        if key and calls[v.name]:
            p = config.PRICE_PER_1M_INPUT[key]
            avg = tokens[v.name] / calls[v.name]
            cost[v.name] = {
                "currency": p["currency"], "list_price_per_1M_input": p["price"],
                "avg_input_tokens_per_call": round(avg, 1),
                "estimated_cost_per_1000_messages_no_dedupe": round(avg * 1000 * p["price"] / 1e6, 5),
                "estimated_cost_this_run": round(tokens[v.name] * p["price"] / 1e6, 6),
            }
            fx = config.USD_INR if p["currency"] == "USD" else 1.0
            cost[v.name]["inr_per_1000_messages_no_dedupe"] = round(avg * 1000 * p["price"] * fx / 1e6, 4)
            cost[v.name]["inr_this_run"] = round(tokens[v.name] * p["price"] * fx / 1e6, 5)
    (out_dir / "run_log.json").write_text(json.dumps({
        "messages": len(rows), "unique_texts": len(uniques),
        "voters": {v.name: v.model for v in voters}, "tau": args.tau, "flag_high": config.FLAG_HIGH,
        "questions_version": config.QUESTIONS_VERSION,
        "input_tokens": dict(tokens), "ok_calls": dict(calls), "cost": cost, "generation": gen_log,
        "usd_inr": config.USD_INR, "replay": args.replay,
        "note": "Prices are config.PRICE_PER_1M_INPUT list prices; re-check before quoting. Cached responses count tokens from the original call.",
    }, indent=2))

    if args.record_replay:
        import shutil
        dest = Path(args.record_replay)
        for src in providers.USED | generate.USED:
            root = generate.CACHE.parent if src.is_relative_to(generate.CACHE.parent) else providers.CACHE_DIR
            target = dest / src.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)
        print(f"recorded {len(providers.USED | generate.USED)} saved responses into {dest}/")
    missing = sum(1 for t in uniques for o in outputs[t] if not o.ok)
    if args.replay and missing:
        print(f"replay: {missing} texts had no saved response (new messages need API keys)")
    print(f"wrote {out_dir}/ (results.csv, submission_intents.csv, review_queue.csv, report.md, run_log.json)")
    print("status:", dict(st))
    if review:
        print(f"{len(review)} unique texts need review -> {out_dir}/review_queue.csv")


if __name__ == "__main__":
    main()
