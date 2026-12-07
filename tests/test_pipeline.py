"""Offline tests: python -m unittest -v   (no network, no keys)."""
import csv
import re
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent / "pipeline"
sys.path.insert(0, str(HERE))

import config  # noqa: E402
from normalise import normalise
from providers import MockVoter, VoterOutput, parse_answers
from rules import apply_rules
from vote import decide



def out(voter, intent, conf, flags=None, probs=None, sit_probs=None):
    return VoterOutput(voter=voter, model="t", ok=True, intent=intent, conf=conf,
                       flags=flags or {}, probs=probs or {}, sit_probs=sit_probs or {})


class Normalise(unittest.TestCase):
    def test_noise_stripped(self):
        self.assertEqual(normalise("Urgent!! STOP ?"), "stop")
        self.assertEqual(normalise("Pls reply Please cancel my order and return my money pls"),
                         "cancel my order and return my money")
        self.assertEqual(normalise("hello sir, OTP nahi aa raha login ke liye asap"),
                         "otp nahi aa raha login ke liye")
        self.assertEqual(normalise("Please help. mat bhejo message baar baar"), "mat bhejo message baar baar")

    def test_never_empty(self):
        self.assertTrue(normalise("please"))


class Rules(unittest.TestCase):
    def test_gold_templates(self):
        with open(HERE / "gold_templates.csv", encoding="utf-8") as f:
            gold = list(csv.DictReader(f))
        bad = [(g["normalised_text"], apply_rules(g["normalised_text"]).intent, g["intent"])
               for g in gold if apply_rules(g["normalised_text"]).intent != g["intent"]]
        self.assertEqual(bad, [])

    def test_priority_money_debited_beats_access(self):
        r = apply_rules("upi se pay kiya, amount deducted, access nahi mila")
        self.assertEqual(r.intent, "payment_failed")
        self.assertTrue(r.ambiguous)

    def test_locked_after_payment_is_access(self):
        self.assertEqual(apply_rules("module 3 locked even after payment").intent, "course_access")

    def test_stop_is_hard(self):
        self.assertTrue(apply_rules("stop sending messages").hard_stop)
        self.assertFalse(apply_rules("my payment stopped working").hard_stop)


class RulesNew(unittest.TestCase):
    def test_negated_job_is_not_job(self):
        self.assertEqual(apply_rules("job nahi chahiye, bas certificate chahiye").intent,
                         "certificate_not_received")
        self.assertEqual(apply_rules("refund nahi chahiye bas access do").intent, "course_access")

    def test_plain_negative_complaints_still_count(self):
        self.assertEqual(apply_rules("i have not received certificate").intent, "certificate_not_received")
        self.assertEqual(apply_rules("no access to course").intent, "course_access")

    def test_app_problem(self):
        self.assertEqual(apply_rules("app band ho jata hai khud se").intent, "app_problem")
        self.assertEqual(apply_rules("course khul nahi raha app me").intent, "course_access")
        self.assertEqual(apply_rules("app me login karte hi logout ho jata hai").intent, "login_issue")


class StopGate(unittest.TestCase):
    def test_confirmed_stop(self):
        d = decide(apply_rules("stop"), [out("a", "stop_messages", 0.9, {"opt_out": 0.95})])
        self.assertEqual((d.intent, d.status), ("stop_messages", "hard_stop"))

    def test_models_overrule_stop(self):
        d = decide(apply_rules("video stop ho gaya beech mein"),
                   [out("a", "course_access", 0.97, {"opt_out": 0.02}),
                    out("b", "course_access", 0.99, {"opt_out": 0.01})])
        self.assertEqual((d.intent, d.status), ("course_access", "auto"))
        self.assertIn("stop rule overruled", d.reason)

    def test_unsure_stop_goes_to_review(self):
        d = decide(apply_rules("stop"), [out("a", "stop_messages", 0.9, {"opt_out": 0.5})])
        self.assertEqual(d.status, "needs_review")


class StopLabelGate(unittest.TestCase):
    def test_model_stop_without_opt_out_goes_to_review(self):
        d = decide(apply_rules("messages bhejte raho, mujhe updates chahiye"),
                   [out("a", "stop_messages", 0.87, {"opt_out": 0.04}),
                    out("b", "stop_messages", 0.83, {"opt_out": 0.04})])
        self.assertEqual(d.status, "needs_review")


class SoloModel(unittest.TestCase):
    def test_sure_single_model_is_auto(self):
        d = decide(apply_rules("certifcate kab milegaa"), [out("snap", "certificate_not_received", 0.97)])
        self.assertEqual(d.status, "auto")

    def test_unsure_single_model_goes_to_review(self):
        d = decide(apply_rules("certifcate kab milegaa"), [out("snap", "certificate_not_received", 0.75)])
        self.assertEqual(d.status, "low_support")

    def test_rules_alone_still_review(self):
        d = decide(apply_rules("price kya hai"), [])
        self.assertEqual(d.status, "low_support")


class Mentions(unittest.TestCase):
    def test_not_raised_candidate_dropped(self):
        m = {"mention_job_guarantee_question": 0.05, "mention_certificate_not_received": 0.6}
        d = decide(apply_rules("hmm"), [out("a", "job_guarantee_question", 0.8, m),
                                        out("b", "certificate_not_received", 0.7, m)])
        self.assertEqual((d.intent, d.status), ("certificate_not_received", "flag_resolved"))

    def test_two_topics_shown(self):
        import pipeline
        m = {"multi_intent": 0.9, "mention_login_issue": 0.95, "mention_price_question": 0.9,
             "mention_refund_request": 0.02}
        d = decide(apply_rules("login nahi ho raha, aur price bhi bata do"),
                   [out("a", "login_issue", 0.8, m), out("b", "login_issue", 0.9, m)])
        multi, raised = pipeline.topics(d)
        self.assertTrue(multi)
        self.assertEqual([k for k, _ in raised], ["login_issue", "price_question"])


class Replies(unittest.TestCase):
    def test_two_parts_in_customer_order(self):
        import replies
        d = replies.draft("login nahi ho raha, aur price bhi bata do", "price_question", "login_issue")
        self.assertEqual([config.LIBRARY[x]["intent"] for x in d.situations], ["login_issue", "price_question"])
        self.assertLess(d.text.index("Saath hi"), d.text.index("Rs 249"))

    def test_stop_is_one_line_only(self):
        import replies
        d = replies.draft("course bekar hai refund do aur messages band karo", "stop_messages", "refund_request")
        self.assertEqual(d.situations, ["stop.unsubscribe"])
        self.assertNotIn("refund", d.text.lower())

    def test_language(self):
        import replies
        self.assertEqual(replies.language("certificate kab milega"), "hi")
        self.assertEqual(replies.language("payment ho gaya par कोर्स"), "hi")
        self.assertEqual(replies.language("can I pay in instalments"), "en")

    def test_situation_picked_from_model_probs(self):
        import replies
        sp = {"price.emi": 0.8, "price.course": 0.1, "login.otp": 0.05}
        d = replies.draft("emi milega kya", "price_question",
                          outputs=[out("a", "price_question", 0.9, sit_probs=sp)])
        self.assertEqual((d.situations, d.source), (["price.emi"], "library"))
        self.assertIn("EMI", d.text)

    def test_weak_match_flagged(self):
        import replies
        sp = {"price.emi": 0.2, "price.course": 0.2}
        d = replies.draft("kuch bhi", "price_question", outputs=[out("a", "price_question", 0.9, sit_probs=sp)])
        self.assertEqual(d.source, "low_match")

    def test_vague_reply(self):
        import replies
        d = replies.draft("hello?", "vague")
        self.assertTrue(d.situations[0].startswith("vague."))

    def test_every_pair_under_60_words_no_emoji(self):
        import itertools
        import replies
        for text in ("x", "kya hai"):
            for a, b in itertools.permutations(replies.BY_INTENT, 2):
                d = replies.draft(text, a, b)
                self.assertLessEqual(len(d.text.split()), 60, (a, b, d.text))
                self.assertFalse(any(ord(c) > 0x2000 for c in d.text), d.text)

    def test_library_follows_policy(self):
        for sid, r in config.LIBRARY.items():
            self.assertIn(r["intent"], config.INTENTS, sid)
            for col in ("reply_hinglish", "reply_english"):
                t = r[col].lower()
                self.assertLessEqual(len(t.split()), 60, sid)
                self.assertNotIn("instant", t, sid)
                self.assertNotIn("guarantee", t, sid)
                for price in re.findall(r"rs (\d(?:[\d,]*\d)?)", t):
                    self.assertIn(price, {"249", "1,499"}, sid)
        for intent in config.INTENTS:
            self.assertTrue(any(r["intent"] == intent for r in config.LIBRARY.values()), intent)

    def test_submission_only_policy_intents(self):
        self.assertEqual(config.SUBMIT_MAP["app_problem"], "course_access")
        self.assertIn("vague", config.INTERNAL_ONLY)


class Generate(unittest.TestCase):
    def test_code_checks_catch_policy_breaks(self):
        import generate
        msg = "refund kab milega bhai"
        self.assertEqual(generate.code_checks(msg, "Refund 7 din mein milta hai, registered number bhejiye."), [])
        self.assertIn("instant", generate.code_checks(msg, "Instant refund mil jayega aapko abhi."))
        self.assertTrue(any("price" in f for f in generate.code_checks(msg, "Course Rs 199 ka hai abhi.")))
        self.assertIn("job promise", generate.code_checks("job milegi kya", "Haan, 100% job milegi aapko."))
        self.assertIn("language", generate.code_checks(msg, "Your refund will arrive in seven days."))
        self.assertTrue(any("words" in f for f in generate.code_checks(msg, "kya " * 61)))
        leaked = ("Customer says login nahi ho raha, no specific error. Ask for registered number." + chr(10) + chr(10) +
                  "Login nahi ho raha, kripya app update kijiye aur registered number bhejiye.")
        self.assertIn("meta text", generate.code_checks("login nahi ho raha", leaked))

    def test_generator_flow_and_stop_never_generated(self):
        import generate

        class Fake:
            name, model = "fake", "fake"

            def __init__(self, replies):
                self.replies = list(replies)

            def generate(self, system, user):
                return self.replies.pop(0), {"input_tokens": 10, "output_tokens": 5}

        ok = "OTP 2 minute baad resend kijiye aur registered number bhejiye."
        msg = "login nahi ho raha"
        r = generate.generate_reply(Fake([ok]), None, msg, ["login_issue"], use_cache=False)
        self.assertEqual(r.source, "llm:fake")
        too_long = "kya " * 70
        r = generate.generate_reply(Fake([too_long, ok]), None, msg, ["login_issue"], use_cache=False)
        self.assertEqual((r.source, r.usage.get("retried")), ("llm:fake", 1))
        r = generate.generate_reply(Fake([too_long, too_long]), None, msg, ["login_issue"], use_cache=False)
        self.assertEqual(r.source, "llm_rejected")
        r = generate.generate_reply(Fake([ok]), None, "stop", ["stop_messages"], use_cache=False)
        self.assertEqual(r.source, "not_generated")

    def test_prompt_has_policy_and_examples(self):
        import generate
        self.assertIn("Rs 249", generate.system_prompt())
        u = generate.user_prompt("login nahi ho raha, price bhi", ["login_issue", "price_question"], "hi")
        self.assertIn("login.otp", u)
        self.assertIn("price.emi", u)


class TwoIntentVote(unittest.TestCase):
    def test_two_intents_settled_by_priority(self):
        m = {"multi_intent": 0.9, "mention_login_issue": 0.95, "mention_price_question": 0.95}
        d = decide(apply_rules("login nahi ho raha, aur price bhi bata do"),
                   [out("a", "login_issue", 0.6, m), out("b", "login_issue", 0.8, m)])
        self.assertEqual((d.intent, d.status), ("price_question", "flag_resolved"))


class Vote(unittest.TestCase):
    def test_hard_stop_wins(self):
        d = decide(apply_rules("stop"), [out("a", "price_question", 0.99)])
        self.assertEqual((d.intent, d.status), ("stop_messages", "hard_stop"))

    def test_unanimous_auto(self):
        d = decide(apply_rules("price kya hai"), [out("a", "price_question", 0.9), out("b", "price_question", 0.8)])
        self.assertEqual((d.intent, d.status), ("price_question", "auto"))

    def test_low_confidence_abstains(self):
        d = decide(apply_rules("price kya hai"), [out("a", "login_issue", 0.3), out("b", "login_issue", 0.4)])
        self.assertEqual(d.status, "low_support")  # only rules voted
        self.assertEqual(d.intent, "price_question")

    def test_flag_resolves_payment_vs_access(self):
        r = apply_rules("upi se pay kiya, amount deducted, access nahi mila")
        d = decide(r, [out("a", "course_access", 0.9, {"money_debited": 0.95}),
                       out("b", "course_access", 0.8, {"money_debited": 0.9})])
        # rules say payment_failed, models say course_access (2 vs 1) -> flag decides
        self.assertEqual((d.intent, d.status), ("payment_failed", "flag_resolved"))

    def test_flag_never_introduces_new_label(self):
        d = decide(apply_rules("hmm"), [out("a", "login_issue", 0.9, {"money_debited": 0.99}),
                                        out("b", "price_question", 0.9, {"money_debited": 0.99})])
        self.assertNotEqual(d.intent, "payment_failed")
        self.assertEqual(d.status, "needs_review")

    def test_majority(self):
        # rules + a say price (2 votes), b says login (1 vote)
        d = decide(apply_rules("price kya hai"), [out("a", "price_question", 0.9), out("b", "login_issue", 0.9)])
        self.assertEqual((d.intent, d.status), ("price_question", "majority"))

    def test_no_voters_rules_only(self):
        d = decide(apply_rules("price kya hai"), [])
        self.assertEqual(d.status, "low_support")


class Parse(unittest.TestCase):
    def test_subq_shape(self):
        a = {"intent": {"choice": "login_issue", "confidence": 0.9, "probabilities": {"login_issue": 0.9}},
             "opt_out": {"noul": 0.01}, "money_debited": 0.2}
        intent, conf, probs, flags = parse_answers(a)
        self.assertEqual((intent, conf), ("login_issue", 0.9))
        self.assertEqual(flags["opt_out"], 0.01)
        self.assertEqual(flags["money_debited"], 0.2)

    def test_invalid_intent_rejected(self):
        self.assertIsNone(parse_answers({"intent": {"choice": "nonsense", "confidence": 1}})[0])

    def test_mock_shape(self):
        answers, _ = MockVoter().call("stop")
        self.assertIn(parse_answers(answers)[0], config.INTENTS)


class Replay(unittest.TestCase):
    """Replay mode: no keys, no network; saved answers only."""

    def setUp(self):
        import os
        import providers
        import generate
        self.providers, self.generate = providers, generate
        self.saved = (providers.REPLAY, generate.REPLAY, os.environ.pop("SUBQ_API_KEY", None))
        providers.REPLAY = generate.REPLAY = True

    def tearDown(self):
        import os
        self.providers.REPLAY, self.generate.REPLAY, key = self.saved
        if key:
            os.environ["SUBQ_API_KEY"] = key

    def test_snap_without_key_and_missing_answer(self):
        v = self.providers.SubqVoter()            # no key needed in replay
        out = v.run("a message that was never saved 12345")
        self.assertFalse(out.ok)
        self.assertIn("replay", out.error)

    def test_saved_answer_is_used(self):
        import json
        import tempfile
        old = self.providers.CACHE_DIR
        with tempfile.TemporaryDirectory() as d:
            self.providers.CACHE_DIR = Path(d)
            v = self.providers.SubqVoter()
            path = v._cache_path("refund chahiye")
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({"voter": "snap", "model": v.model, "ok": True,
                                        "intent": "refund_request", "conf": 0.97}))
            out = v.run("refund chahiye")
            self.providers.CACHE_DIR = old
        self.assertTrue(out.ok)
        self.assertEqual(out.intent, "refund_request")


if __name__ == "__main__":
    unittest.main()
