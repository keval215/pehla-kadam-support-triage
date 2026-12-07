# Hard set results

Final = right label and not sent to review (for `vague`: sent to review). Silent wrong = wrong label that skipped review (the dangerous case).

| category | n | final correct | to review | silent wrong | rules | snap |
|---|---|---|---|---|---|---|
| spelling | 16 | 16/16 | 0 | 0 | 6/16 | 16/16 |
| devanagari | 9 | 9/9 | 0 | 0 | 2/9 | 9/9 |
| paraphrase | 11 | 11/11 | 0 | 0 | 2/11 | 11/11 |
| trap | 11 | 10/11 | 1 | 0 | 4/11 | 11/11 |
| multi | 7 | 6/7 | 1 | 0 | 7/7 | 2/7 |
| vague | 8 | 7/8 | 1 | 0 | 0/8 | 8/8 |
| **total** | 62 | 59/62 | 3 | 0 | 21/62 | 57/62 |

## Rows not handled correctly

| id | cat | message | gold | final | status | rules | snap |
|---|---|---|---|---|---|---|---|
| H039 | trap | app band karna padta hai baar baar, video load nahi hota | app_problem | app_problem | low_support | stop_messages | app_problem 0.89 |
| H049 | multi | payment fail hua, ab mujhe refund do | payment_failed | payment_failed | low_support | payment_failed | refund_request 0.49 |
| H062 | vague | messages bhejte raho, mujhe updates chahiye | vague | vague | low_support | - | vague 0.81 |

## Two-intent detection

| id | cat | message | final | two_intents | second (conf) | topics raised |
|---|---|---|---|---|---|---|
| H039 | trap | app band karna padta hai baar baar, video load nahi hota | app_problem | yes | course_access 0.99 | app_problem 1.00; course_access 0.99 |
| H048 | multi | paisa kat gaya, refund chahiye | payment_failed | yes | refund_request 1.00 | refund_request 1.00; payment_failed 0.97 |
| H049 | multi | payment fail hua, ab mujhe refund do | payment_failed | yes | refund_request 1.00 | refund_request 1.00; payment_failed 1.00 |
| H050 | multi | course bekar hai refund do aur messages band karo | stop_messages | yes | refund_request 1.00 | refund_request 1.00; stop_messages 1.00 |
| H051 | multi | certificate nahi mila aur job ka kya hua | job_guarantee_question | yes | certificate_not_received 1.00 | certificate_not_received 1.00; job_guarantee_question 1.00 |
| H052 | multi | login nahi ho raha, aur price bhi bata do | price_question | yes | login_issue 1.00 | price_question 1.00; login_issue 1.00 |
| H053 | multi | fees bahut zyada hai, cancel karke paise wapas do | refund_request | no |   | refund_request 1.00 |
| H054 | multi | otp nahi aa raha aur course bhi nahi khul raha | login_issue | yes | course_access 1.00 | login_issue 1.00; course_access 1.00 |
