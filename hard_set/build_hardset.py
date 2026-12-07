"""Build the hard stress-test set: messages NOT in the 200-row data.

Writes:
  hardset.csv        message_id,received_at,message,category,gold   (master)
  hardset_input.csv  message_id,received_at,message                 (pipeline --input)
  hardset_gold.csv   normalised_text,intent                         (pipeline --gold, excludes REVIEW rows)

gold = REVIEW means no intent fits; the right outcome is the review queue.
Multi-intent rows follow the agreed priority:
  stop > payment_failed > refund > job > certificate > price > login > course_access
Run from the pipeline/ folder:  python ../hardset/build_hardset.py
"""
import csv
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "pipeline"))
from normalise import normalise  # noqa: E402

ROWS = [
    # --- spelling variants -------------------------------------------------
    ("spelling", "pese kat gaye par course nhi khula", "payment_failed"),
    ("spelling", "paise kaat liye account se, course ab tak nai mila", "payment_failed"),
    ("spelling", "mera paisa cut ho gaya lekin access nhi aaya", "payment_failed"),
    ("spelling", "certifcate kab milegaa", "certificate_not_received"),
    ("spelling", "certi nahi mila abhi tak", "certificate_not_received"),
    ("spelling", "otp nai aa rha", "login_issue"),
    ("spelling", "pasword bhool gya, reset mail bhi nhi aya", "login_issue"),
    ("spelling", "corse ki fees kitni h", "price_question"),
    ("spelling", "kitne ka h ye course", "price_question"),
    ("spelling", "rifund chahiye mujhe", "refund_request"),
    ("spelling", "paise wapis karo", "refund_request"),
    ("spelling", "naukri milegi kya iske baad", "job_guarantee_question"),
    ("spelling", "placment hoga kya", "job_guarantee_question"),
    ("spelling", "vidio chal nhi rhi", "course_access"),
    ("spelling", "msg mat bhejna ab", "stop_messages"),
    ("spelling", "unsubscrib karo mujhe", "stop_messages"),
    # --- Devanagari / mixed script -----------------------------------------
    ("devanagari", "पैसा कट गया but course nahi khula", "payment_failed"),
    ("devanagari", "सर्टिफिकेट कब मिलेगा", "certificate_not_received"),
    ("devanagari", "मुझे रिफंड चाहिए", "refund_request"),
    ("devanagari", "ओटीपी नहीं आ रहा", "login_issue"),
    ("devanagari", "कोर्स की कीमत क्या है", "price_question"),
    ("devanagari", "क्या नौकरी की गारंटी है", "job_guarantee_question"),
    ("devanagari", "मैसेज मत भेजो", "stop_messages"),
    ("devanagari", "वीडियो नहीं चल रहा", "course_access"),
    ("devanagari", "payment ho gaya par कोर्स नहीं दिख रहा", "course_access"),
    # --- English paraphrases (no keywords from the rules) -------------------
    ("paraphrase", "I was charged but never got access to the course", "payment_failed"),
    ("paraphrase", "bank shows the transaction went through but the app says unpaid", "payment_failed"),
    ("paraphrase", "I'd like my money returned, the course isn't what I expected", "refund_request"),
    ("paraphrase", "will recruiters reach out after I complete this", "job_guarantee_question"),
    ("paraphrase", "my completion certificate link gives a 404", "certificate_not_received"),
    ("paraphrase", "is there any concession for college students", "price_question"),
    ("paraphrase", "can I pay in instalments", "price_question"),
    ("paraphrase", "the app keeps signing me out every few minutes", "login_issue"),
    ("paraphrase", "lesson 3 is greyed out even though I bought the full pack", "course_access"),
    ("paraphrase", "please take me off your mailing list", "stop_messages"),
    ("paraphrase", "no more whatsapp texts please", "stop_messages"),
    # --- traps: a keyword of one intent, meaning of another ------------------
    ("trap", "video stop ho gaya beech mein", "course_access"),
    ("trap", "stop button dabane se video ruk jata hai, aage nahi chalta", "course_access"),
    ("trap", "app band karna padta hai baar baar, video load nahi hota", "app_problem"),
    ("trap", "app band ho jata hai khud se", "app_problem"),
    ("trap", "refund nahi chahiye bas access do", "course_access"),
    ("trap", "job nahi chahiye, bas certificate chahiye", "certificate_not_received"),
    ("trap", "price ki baat nahi hai, login nahi ho raha", "login_issue"),
    ("trap", "certificate course ka price kya hai", "price_question"),
    ("trap", "otp aaya, login ho gaya, but course khali dikh raha hai", "course_access"),
    ("trap", "payment successful hua, but module 2 locked hai", "course_access"),
    ("trap", "free mein milega kya ye course", "price_question"),
    # --- two intents: priority order decides ---------------------------------
    ("multi", "paisa kat gaya, refund chahiye", "payment_failed"),
    ("multi", "payment fail hua, ab mujhe refund do", "payment_failed"),
    ("multi", "course bekar hai refund do aur messages band karo", "stop_messages"),
    ("multi", "certificate nahi mila aur job ka kya hua", "job_guarantee_question"),
    ("multi", "login nahi ho raha, aur price bhi bata do", "price_question"),
    ("multi", "fees bahut zyada hai, cancel karke paise wapas do", "refund_request"),
    ("multi", "otp nahi aa raha aur course bhi nahi khul raha", "login_issue"),
    # --- vague: no intent fits, should go to review --------------------------
    ("vague", "hello?", "vague"),
    ("vague", "kab tak?", "vague"),
    ("vague", "same problem as yesterday", "vague"),
    ("vague", "koi reply kyu nahi kar raha", "vague"),
    ("vague", "ok", "vague"),
    ("vague", "\U0001F621\U0001F621\U0001F621", "vague"),
    ("vague", "sir please call me", "vague"),
    ("vague", "messages bhejte raho, mujhe updates chahiye", "vague"),
]


def main():
    master, inp, gold = [], [], {}
    for i, (cat, msg, label) in enumerate(ROWS, 1):
        mid = f"H{i:03d}"
        ts = f"2026-12-07 10:{i % 60:02d}"
        master.append({"message_id": mid, "received_at": ts, "message": msg, "category": cat, "gold": label})
        inp.append({"message_id": mid, "received_at": ts, "message": msg})
        if label != "REVIEW":
            gold[normalise(msg)] = label
    for name, rows in (("hardset.csv", master), ("hardset_input.csv", inp)):
        with open(HERE / name, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    with open(HERE / "hardset_gold.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["normalised_text", "intent"])
        w.writerows(gold.items())
    print(f"{len(master)} rows ({len(gold)} gold-labelled, {len(master) - len(gold)} REVIEW)")


if __name__ == "__main__":
    main()
