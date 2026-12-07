# Pehla Kadam: WhatsApp support triage

Classify 200 Hinglish / English WhatsApp messages into the 8 policy intents and draft a reply for each one under `reply_policy.txt`. **No generative LLM decides the label.** Labels come from keyword rules plus a decision model (SubQ Snap) that answers multiple-choice and yes/no questions with probabilities. A generative model (Claude Haiku 5.5) is used only to write a reply when the reply library has no good match, and every reply it writes is checked before use.

![Pehla Kadam support pipeline: intake, keyword rules and SubQ Snap classify, vote and gates decide, reply library with Claude Haiku 5.5 fallback, STOP and review branches, submission files](docs/diagram/pipeline_diagram.svg)

Interactive version (zoom, trace a route, export): download [`docs/diagram/pipeline_diagram.html`](docs/diagram/pipeline_diagram.html) and open it in a browser; it works offline.

**Demo video (77 s):** click the image to download [`docs/demo/pehla_kadam_demo.mp4`](docs/demo/pehla_kadam_demo.mp4) (2.3 MB, plays in any video player). It walks through the pipeline with three real examples, the no-keys replay command, and the results.

[![Pehla Kadam demo video: pipeline walkthrough with real examples](docs/demo/thumbnail.png)](docs/demo/pehla_kadam_demo.mp4)

---

## Results at a glance

| | Main 200 | Hard set (62, written by us) |
|---|---|---|
| Final label matches our gold label | **200 / 200** | **59 / 62** |
| Sent to human review | 0 | 3 (all 3 had the right label, confidence too low) |
| Wrong label that skipped review | **0** | **0** |
| Replies written by Haiku | 0 (library matched every message) | 7, all 7 passed the checks |
| Cost of the run | ₹0.31 (Snap) | ₹0.48 (Snap) + ₹0.11 (Haiku) |
| Cost per 1,000 messages | **≈ ₹7.70** (Snap, no dedupe) + ≈ ₹0.015 per Haiku reply | |

₹92 = $1 throughout. **Important:** the "200/200" is measured against labels *we* wrote (`pipeline/gold_templates.csv`), not labels from Pehla Kadam. See [Honest limits](#honest-limits).

---

## Folder structure

```
pehla_kadam/
├── README.md                  this file
├── requirements.txt
├── data/
│   ├── support_messages_200.csv   the 200 messages (input)
│   └── reply_policy.txt           the reply rules (input)
├── pipeline/                  the code
│   ├── pipeline.py            entry point: runs every stage, writes outputs
│   ├── config.py              intents, Snap questions, thresholds, prices
│   ├── normalise.py           clean + dedupe text
│   ├── rules.py               keyword rules, hard STOP rule, negation guard
│   ├── providers.py           SubQ Snap client (HTTPS), optional Sarvam Prism, mock
│   ├── vote.py                vote, STOP gate, solo-model rule, two-intent priority
│   ├── replies.py             pick reply(s) from the library, policy rules, 60-word cap
│   ├── generate.py            Claude Haiku 5.5 fallback + code checks + Snap reply check
│   ├── reply_library.csv      24 approved reply situations (Hinglish + English)
│   └── gold_templates.csv     our labels for the 40 unique texts in the 200
├── hard_set/                  stress test we built
│   ├── build_hardset.py       makes the 62 hard rows (6 categories)
│   ├── hardset.csv / hardset_input.csv / hardset_gold.csv
│   ├── score_hardset.py       scores a run per category
│   └── replies_review.py      prints every drafted reply for reading
├── tests/
│   └── test_pipeline.py       43 offline tests (no network, no keys)
├── replay_data/               saved API responses for --replay (102 Snap answers, 7 Haiku replies)
├── outputs/
│   ├── main_200/              final run on the 200  ← the submission
│   │   ├── submission_intents.csv   message_id, intent (8 policy labels only)
│   │   ├── results.csv              every column: votes, confidences, reply, reply source…
│   │   ├── review_queue.csv         what a person should check (empty here)
│   │   ├── report.md                human-readable summary
│   │   └── run_log.json             tokens and cost
│   └── hard_set/              final run on the hard set (+ hardset_report.md, replies_review.md)
└── docs/
    ├── demo/                  demo video (MP4), its thumbnail, and make_demo.py that renders it
    ├── diagram/               pipeline diagram: SVG (shown above), interactive HTML, source JSON
    └── history/               hard-set report from BEFORE the fixes (kept for the record)
```

## How to run

### Without API keys (replay mode)

No keys, no credits, no network. `replay_data/` holds the saved Snap answers and Haiku replies from the final runs, so the whole pipeline reruns and reproduces `outputs/` exactly. Python 3.10+ only; nothing to install.

```powershell
python pipeline/pipeline.py --replay --out outputs/replay_main
python pipeline/pipeline.py --replay --input hard_set/hardset_input.csv --gold hard_set/hardset_gold.csv --out outputs/replay_hard
python hard_set/score_hardset.py outputs/replay_hard/results.csv
python -m unittest discover -s tests
```

Replay covers only the messages that were saved (the 200 and the 62 hard-set rows). A new message has no saved answer: the keyword rules still run and it goes to the review queue. To classify new messages, use live mode.

### Live mode (with API keys)

```powershell
pip install -r requirements.txt
$env:SUBQ_API_KEY = "<your SubQ key>"
$env:ANTHROPIC_API_KEY = "<your Anthropic key>"
python pipeline/pipeline.py --out outputs/main_200
python pipeline/pipeline.py --input hard_set/hardset_input.csv --gold hard_set/hardset_gold.csv --out outputs/hard_set
```

Keys are read from environment variables only; none are stored in the code or in `replay_data/`. Live responses are cached under `pipeline/cache/` (not shipped), so a rerun with the same inputs costs nothing. `--generator none` skips Haiku; `--voters snap,prism` adds Sarvam Prism as a second voter.

---

## How the pipeline works

1. **Normalise + dedupe.** Lowercase, fix spacing and repeated letters, keep Devanagari. The 200 rows collapse to **40 unique texts**, so Snap is called 40 times, not 200.
2. **Keyword rules.** Regexes per intent (Roman Hindi spellings and Devanagari) with a **negation guard**: "job *nahi chahiye*" does not count as a job question. The word "stop" fires the **hard STOP rule**.
3. **SubQ Snap (decision model).** One call per text asks:
   - which of the intents it is (with probabilities),
   - yes/no flags: `opt_out`, `money_debited`, `wants_refund`, `job_expectation`, `multi_intent`,
   - one short yes/no question per intent: "is this topic raised?",
   - which of the 24 library situations fits best.
4. **Vote + gates** (`vote.py`):
   - **STOP gate:** a hard STOP needs Snap's `opt_out ≥ 0.8`. If `opt_out ≤ 0.2`, the STOP vote is dropped ("video stop ho gaya" is not an opt-out). Anything in between goes to review. A STOP label coming from Snap also needs `opt_out ≥ 0.8`.
   - **Agreement:** rules and Snap agree → `auto`. If the rules don't fire, Snap alone is accepted only at **confidence ≥ 0.90**; below that the message goes to review.
   - **Disagreement:** settled by the yes/no flags (e.g. "job nahi chahiye, bas certificate chahiye" → certificate, because the job topic is *not raised*). If the customer really asked two things, the primary label follows a fixed priority: stop > payment > refund > job > certificate > price > login > access.
   - Still unclear → **review queue**, with the best guess filled in.
5. **Reply from the library** (`replies.py`). For each intent, take the library situation Snap ranked highest. If the customer asked two things, answer **both, in the order they wrote them**. Policy rules: STOP gets one line and nothing else; payment + refund gets the auto-reversal answer only (never an "instant refund"); 60 words maximum; Hinglish in, Hinglish out; no emojis.
6. **Haiku 5.5 fallback** (`generate.py`). Runs only if the best library match is below 0.40. Haiku gets the policy and the approved replies for those topics. Its reply must pass:
   - **code checks:** ≤ 60 words, no emoji, only the prices ₹249 / ₹1,499, no "instant", no job promise, same language as the customer, no leaked notes ("Customer says…");
   - a **Snap check:** "does this reply address everything the customer asked?" ≥ 0.70.
   One retry is told what failed. If it fails again, the library draft is kept and the message goes to review. STOP replies are never generated.
7. **Output.** `app_problem` (an internal label for app crashes) is submitted as `course_access`. `vague` (internal) is submitted as the best real intent and answered from the library's vague replies.

---

## Why these models

### Classification: SubQ Snap 1.3 (decision model)
The brief ruled out a generative LLM in the classification step. Decision models fit: they answer a fixed question with a probability per option instead of writing free text. That means there is nothing to parse, and the confidence can drive the review gate.

| | SubQ Snap 1.3 | Sarvam Prism |
|---|---|---|
| Hard set, model alone (62) | **57** | 56 |
| Trap rows (11) | **11** | 8 |
| Confidence | well spread (0.49–1.00), so low = actually unsure | bunched at 0.93–0.96 even when wrong |
| Price | $0.04 / 1M input (≈ ₹3.7), output free | ₹4 / 1M input, output free |

We first ran **both** as voters (≈ ₹20 per 1,000 messages). Snap was more accurate on the traps and its confidence was usable, so we went **Snap-only** with the 0.90 solo rule and shorter topic questions: **≈ ₹7.70 per 1,000**. The trade-off: after the fixes, the two-model setup got 61 / 62 hard-set rows right. Snap-only gets 59 / 62, with 3 more sent to review, and still 0 wrong labels skip review. Prism is still in the code as an optional second voter.

### Replies: Claude Haiku 5.5 (fallback only)
Most replies come from the library, which costs nothing and is pre-approved. For weak matches we needed a cheap model that follows the policy closely in Hinglish.

| Model (per 1M tokens, in / out) | Why not / why |
|---|---|
| **Claude Haiku 5.5** — $0.10 / $0.50 | Chosen. Cheapest option tried; 7/7 replies passed the checks; ≈ ₹0.015 per reply. |
| Claude Haiku 4.5 — $1 / $5 | 10× the price for this short task. |
| Gemini 3.1 Flash-Lite — $0.25 / $1.50 | Priced; code written and then removed to lock one provider (fewer keys, one set of checks). |
| Gemini 3.8 Flash — $0.75 / $3.75 (rising to $1.50 / $7.50 after 31 Dec 2026) | More expensive, price rising. |

Prices are list prices checked in December 2026; they change, so re-check before quoting.

---

## Cost

| Item | Unit | ₹ |
|---|---|---|
| Snap, per message (≈ 2,092 input tokens, output free) | 1 call | ≈ 0.0077 |
| Snap, 1,000 messages, no dedupe | | **≈ 7.70** |
| Haiku 5.5, per generated reply (≈ 1,030 in / 126 out) | 1 reply | ≈ 0.015 |
| Main 200 run (40 Snap calls, 0 Haiku) | | 0.31 |
| Hard set run (62 Snap calls, 7 Haiku) | | 0.48 + 0.11 |

Where the cost goes: Snap input tokens are almost all the question text (the intent list, flags and 24 situations), not the customer message. Dedupe cuts calls by 5× on this data (200 → 40).

---

## The hard set: what broke and how we fixed it

The 200 messages turned out to be easy: 40 templates repeated. To find the weak spots we wrote **62 harder messages** in 6 categories: misspellings (16), Devanagari / mixed script (9), paraphrases (11), **traps** where a keyword points the wrong way (11), **two-intent** messages (7), and **vague** messages (8).

**First run (rules + Prism + Snap): 55 / 62 right, 5 wrong labels skipped review.** The original report is kept in [`docs/history/`](docs/history/hard_set_run1_two_models_before_fixes.md).

| Problem found | Example | Fix | Now |
|---|---|---|---|
| "stop" as a word ≠ opt-out | "video stop ho gaya beech mein", "stop button dabane se video ruk jata hai" → hard STOP | STOP gate: hard STOP needs `opt_out ≥ 0.8`; `≤ 0.2` drops the STOP vote; in between → review | right label |
| App crashes had no home | "app band karna padta hai baar baar", "app band ho jata hai khud se" → STOP / login | New internal label `app_problem` (submitted as `course_access`) + app keywords + app replies | 1 right; H039 right label but sent to review (Snap 0.89 < 0.90) |
| Negation ignored | "job nahi chahiye, bas certificate chahiye" → job | Negation guard in rules + per-topic "is this raised?" flags pick the topic that is actually raised | certificate ✓ |
| Two questions in one message, voters split | "login nahi ho raha, aur price bhi bata do" → majority picked login | `multi_intent` flag + priority order picks the primary; the reply answers **both**, in the customer's order | ✓, reply covers both |
| Mixed script: paid but can't see course | "payment ho gaya par कोर्स नहीं दिख रहा" → review | Devanagari "course nahi dikh" added to access rules | course_access ✓ |
| Vague messages forced into an intent | "messages bhejte raho, mujhe updates chahiye" | Internal `vague` label → review + library reply asking what they need | 7 / 8 handled, 1 to review |
| Snap-only first sent 37 / 62 to review | single voter was always "low support" | Solo rule: Snap alone accepted at ≥ 0.90 | 3 to review |
| Haiku reply leaked a planning note / ran to 64 words | "Customer says…" | `_META` check, 45-word target, one retry with the failure reasons | 7/7 clean |

**Final hard set (Snap + rules + Haiku): 59 / 62 right, 3 sent to review with the right label, 0 wrong labels skipping review.** Full table: [`outputs/hard_set/hardset_report.md`](outputs/hard_set/hardset_report.md).

The 3 still going to review:
- H039 "app band karna padta hai…": Snap 0.89, just under the 0.90 bar.
- H049 "payment fail hua, ab mujhe refund do": the rules say payment, Snap says refund (0.49).
- H062 "messages bhejte raho, mujhe updates chahiye": vague, 0.81.

Sending these to a person is the intended behaviour.

---

## What we threw away

- **Two decision models as the default** (Prism + Snap). Cost about 2.6× more, and Prism's confidence was not usable. Prism is now optional.
- **Gemini code path.** Written and priced, then removed so there is one reply provider and one set of checks.
- **A file-based "generator"** that read replies I had typed by hand, used to test the checks before we had an API key. Replaced by a fake generator inside the tests.
- **Mock runs.** Early on, a mock voter stood in for the real APIs. All numbers in this README come from real Snap and Haiku calls.
- **Old outputs** from the two-model and exploration runs (only the before-fixes hard-set report is kept, in `docs/history/`).

## Honest limits

- **Our own gold labels.** The 200/200 and 59/62 are measured against labels we wrote, and we also wrote the hard set. An outside labeller may disagree on edge cases (e.g. paid-but-no-access: payment or access?).
- **Haiku is judged on 7 replies.** That is too few to call its quality proven; every generated reply is still checked by code and by Snap.
- **Self-written replies.** The policy has no rules for login, access or app problems, so those library replies are ours and need Pehla Kadam to approve them.
- **No generic "can't log in" situation** in the library; login replies assume OTP trouble.
- **Internal labels are not submittable.** `app_problem` and `vague` are mapped onto the 8 policy labels for the submission, which loses information.
- **Weak match not rechecked.** "Transaction failed twice" matched its situation at 0.51 in the two-model run; it hasn't been rechecked since going Snap-only.
- **Vendor dependency.** Classification needs the SubQ API. If it is down, only the keyword rules run and most messages go to review.
- **Thresholds were tuned on our hard set** (0.90 solo, 0.8 opt-out, 0.40 library match). They are reasonable starting points, not proven values.
