"""Score a pipeline run on the hard set, per category and per voter.

python hard_set/score_hardset.py outputs/hard_set/results.csv
Writes hardset_report.md next to results.csv and prints it.
"""
import csv
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
REVIEW = {"low_support", "needs_review"}

master = {r["message_id"]: r for r in csv.DictReader(open(HERE / "hardset.csv", encoding="utf-8"))}
res = {r["message_id"]: r for r in csv.DictReader(open(sys.argv[1], encoding="utf-8"))}
voters = [v for v in ("rules", "prism", "snap") if v == "rules" or f"{v}_intent" in next(iter(res.values()))]


def pred(r, v):
    return r["rule_intent"] if v == "rules" else r[f"{v}_intent"]


cats = list(dict.fromkeys(m["category"] for m in master.values()))
stat = defaultdict(lambda: defaultdict(int))
rows_out = []
for mid, m in master.items():
    r, g, c = res[mid], m["gold"], m["category"]
    stat[c]["n"] += 1
    to_review = r["status"] in REVIEW
    if g == "REVIEW":
        stat[c]["final_ok"] += to_review
        ok = to_review
    else:
        # final is right if label correct and not sent to review, "safe" if sent to review
        final_ok = r["intent"] == g and not to_review
        stat[c]["final_ok"] += final_ok
        stat[c]["reviewed"] += to_review
        stat[c]["silent_wrong"] += (r["intent"] != g and not to_review)
        ok = final_ok
        for v in voters:
            stat[c][v] += pred(r, v) == g
    if not ok:
        rows_out.append((mid, c, m["message"], g, r["intent"], r["status"],
                         *(f"{pred(r, v) or '-'}" + (f" {float(r[v + '_conf']):.2f}" if v != 'rules' and r.get(v + '_conf') else '')
                           for v in voters)))

L = ["# Hard set results", "",
     "Final = right label and not sent to review (for `vague`: sent to review). "
     "Silent wrong = wrong label that skipped review (the dangerous case).", "",
     "| category | n | final correct | to review | silent wrong | " + " | ".join(voters) + " |",
     "|---|---|---|---|---|" + "---|" * len(voters)]
tot = defaultdict(int)
for c in cats:
    s = stat[c]
    for k, v in s.items():
        tot[k] += v
    vcells = " | ".join(f"{s[v]}/{s['n']}" for v in voters)
    L.append(f"| {c} | {s['n']} | {s['final_ok']}/{s['n']} | {s['reviewed']} | {s['silent_wrong']} | {vcells} |")
nl = sum(stat[c]["n"] for c in cats if all(m["gold"] != "REVIEW" for m in master.values() if m["category"] == c))
L.append(f"| **total** | {tot['n']} | {tot['final_ok']}/{tot['n']} | {tot['reviewed']} | {tot['silent_wrong']} | "
         + " | ".join(f"{tot[v]}/{nl}" for v in voters) + " |")
L += ["", "## Rows not handled correctly", "",
      "| id | cat | message | gold | final | status | " + " | ".join(voters) + " |",
      "|---|---|---|---|---|---|" + "---|" * len(voters)]
L += ["| " + " | ".join(x) + " |" for x in rows_out]
L += ["", "## Two-intent detection", "",
      "| id | cat | message | final | two_intents | second (conf) | topics raised |", "|---|---|---|---|---|---|---|"]
for mid, m in master.items():
    r = res[mid]
    if m["category"] == "multi" or r.get("two_intents") == "yes":
        L.append(f"| {mid} | {m['category']} | {m['message']} | {r['intent']} | {r.get('two_intents', '')} | "
                 f"{r.get('second_intent', '')} {r.get('second_conf', '')} | {r.get('topics_raised', '')} |")
text = "\n".join(L) + "\n"
(Path(sys.argv[1]).parent / "hardset_report.md").write_text(text, encoding="utf-8")
print(text)
