"""Write replies_review.md: every hard-set message with its library reply."""
import csv
import sys
from pathlib import Path

HERE = Path(__file__).parent
master = {r["message_id"]: r for r in csv.DictReader(open(HERE / "hardset.csv", encoding="utf-8"))}
L = ["# Hard set: library replies", "",
     "| id | cat | message | final (submitted) | situations | source | match | reply |",
     "|---|---|---|---|---|---|---|---|"]
for r in csv.DictReader(open(sys.argv[1], encoding="utf-8")):
    m = master[r["message_id"]]
    L.append(f"| {r['message_id']} | {m['category']} | {r['message']} | {r['intent']} ({r['submit_intent']}) | "
             f"{r['reply_situations']} | {r['reply_source']} | {r['reply_match']} | {r['draft_reply']} |")
(Path(sys.argv[1]).parent / "replies_review.md").write_text("\n".join(L) + "\n", encoding="utf-8")
print(f"wrote {Path(sys.argv[1]).parent / 'replies_review.md'}")
