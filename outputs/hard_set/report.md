# Run report

- messages: 62, unique texts: 62
- voters: snap (subq-snap-1.3)
- tau (min model confidence): 0.6, flag-high: 0.8
- questions version: q-83f29835

## Decision status (messages)

| status | messages |
|---|---|
| auto | 49 |
| flag_resolved | 8 |
| low_support | 3 |
| hard_stop | 2 |

## Reply drafts (messages)

library = situation match >= 0.4; low_match = weaker match (candidate for the LLM step); library_default = no model answer.

| source | messages |
|---|---|
| library | 54 |
| llm:claude | 7 |
| low_match | 1 |

## Messages asking two (or more) things

Confidence = models' average yes-probability that the topic is raised. The final label follows the vote; the other topic still needs an answer in the reply.

| text | msgs | final label | topics raised (confidence) | multi_intent |
|---|---|---|---|---|
| app band karna padta hai baar baar, video load nahi hota | 1 | app_problem | app_problem 1.00, course_access 0.99 | 1.00 |
| certificate nahi mila aur job ka kya hua | 1 | job_guarantee_question | certificate_not_received 1.00, job_guarantee_question 1.00 | 1.00 |
| course bekar hai refund do aur messages band karo | 1 | stop_messages | refund_request 1.00, stop_messages 1.00 | 1.00 |
| login nahi ho raha, aur price bhi bata do | 1 | price_question | price_question 1.00, login_issue 1.00 | 1.00 |
| otp nahi aa raha aur course bhi nahi khul raha | 1 | login_issue | login_issue 1.00, course_access 1.00 | 1.00 |
| paisa kat gaya, refund chahiye | 1 | payment_failed | refund_request 1.00, payment_failed 0.97 | 1.00 |
| payment fail hua, ab mujhe refund do | 1 | payment_failed | refund_request 1.00, payment_failed 1.00 | 1.00 |

## Accuracy vs hand-labelled gold (unique texts / message-weighted)

Gold = labels written by hand from your agreed defaults (not the grader's labels). The keyword rules were written while looking at this data, so their score is NOT independent.

| source | answered | correct (texts) | correct (messages) |
|---|---|---|---|
| keyword rules | 29/62 | 72.4% | 72.4% |
| snap (all answers) | 62/62 | 91.9% | 91.9% |
| snap (conf >= tau) | 61/62 | 93.4% | 93.4% |
| **final decision (incl. overrides)** | 62/62 | 100.0% | 100.0% |
| final decision before overrides | 62/62 | 100.0% | 100.0% |

## Confidence sweep (accept = not sent to review)

| tau | accepted msgs | accuracy of accepted | to review |
|---|---|---|---|
| 0.5 | 59 | 100.0% | 3 |
| 0.6 | 59 | 100.0% | 3 |
| 0.7 | 59 | 100.0% | 3 |
| 0.8 | 58 | 100.0% | 4 |
| 0.9 | 57 | 100.0% | 5 |

## Pairwise agreement between voters (unique texts where both answered)

| pair | agree | of |
|---|---|---|
| rules vs snap | 55.2% | 29 |

## Disagreement log (any voters differ)

| text | voters | final | status | reason |
|---|---|---|---|---|
| app band karna padta hai baar baar, video load nahi hota | rules=stop_messages, snap=app_problem | app_problem | low_support | stop rule overruled (opt_out=0.00); only snap voted |
| certificate course ka price kya hai | rules=certificate_not_received, snap=price_question | price_question | flag_resolved | flag mention_price_question=yes |
| certificate nahi mila aur job ka kya hua | rules=job_guarantee_question, snap=certificate_not_received | job_guarantee_question | flag_resolved | flag job_expectation=yes |
| course bekar hai refund do aur messages band karo | rules=stop_messages, snap=refund_request | stop_messages | hard_stop | rule stop.hinglish + opt_out=1.00 |
| i was charged but never got access to the course | rules=course_access, snap=payment_failed | payment_failed | flag_resolved | flag mention_payment_failed=yes |
| login nahi ho raha, aur price bhi bata do | rules=price_question, snap=login_issue | price_question | flag_resolved | two intents, primary by priority |
| otp aaya, login ho gaya, but course khali dikh raha hai | rules=login_issue, snap=course_access | course_access | flag_resolved | flag mention_course_access=yes |
| paisa kat gaya, refund chahiye | rules=payment_failed, snap=refund_request | payment_failed | flag_resolved | flag money_debited=yes |
| payment fail hua, ab mujhe refund do | rules=payment_failed, snap=refund_request | payment_failed | low_support | only rules voted |
| price ki baat nahi hai, login nahi ho raha | rules=price_question, snap=login_issue | login_issue | flag_resolved | flag mention_login_issue=yes |
| stop button dabane se video ruk jata hai, aage nahi chalta | rules=stop_messages, snap=course_access | course_access | auto | stop rule overruled (opt_out=0.00); snap alone, conf 0.92 |
| video stop ho gaya beech mein | rules=stop_messages, snap=course_access | course_access | auto | stop rule overruled (opt_out=0.00); snap alone, conf 1.00 |
| पैसा कट गया but course nahi khula | rules=course_access, snap=payment_failed | payment_failed | flag_resolved | flag money_debited=yes |
