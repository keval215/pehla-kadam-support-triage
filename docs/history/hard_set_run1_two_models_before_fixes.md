# Hard set results

Final = right label and not sent to review (for `vague`: sent to review). Silent wrong = wrong label that skipped review (the dangerous case).

| category | n | final correct | to review | silent wrong | rules | prism | snap |
|---|---|---|---|---|---|---|---|
| spelling | 16 | 16/16 | 0 | 0 | 6/16 | 16/16 | 16/16 |
| devanagari | 9 | 8/9 | 1 | 0 | 1/9 | 8/9 | 9/9 |
| paraphrase | 11 | 11/11 | 0 | 0 | 2/11 | 11/11 | 11/11 |
| trap | 11 | 6/11 | 1 | 4 | 1/11 | 9/11 | 10/11 |
| multi | 7 | 6/7 | 0 | 1 | 7/7 | 4/7 | 2/7 |
| vague | 8 | 8/8 | 0 | 0 | n/a | n/a | n/a |
| **total** | 62 | 55/62 | 2 | 5 | 17/54 | 48/54 | 48/54 |

## Rows not handled correctly

| id | cat | message | gold | final | status | rules | prism | snap |
|---|---|---|---|---|---|---|---|---|
| H025 | devanagari | payment ho gaya par कोर्स नहीं दिख रहा | course_access | course_access | needs_review | - | payment_failed 0.48 | course_access 0.53 |
| H037 | trap | video stop ho gaya beech mein | course_access | stop_messages | hard_stop | stop_messages | course_access 0.97 | course_access 1.00 |
| H038 | trap | stop button dabane se video ruk jata hai, aage nahi chalta | course_access | stop_messages | hard_stop | stop_messages | course_access 0.98 | course_access 0.93 |
| H039 | trap | app band karna padta hai baar baar, video load nahi hota | course_access | stop_messages | hard_stop | stop_messages | course_access 0.96 | course_access 1.00 |
| H040 | trap | app band ho jata hai khud se | course_access | login_issue | low_support | - | login_issue 0.72 | login_issue 0.50 |
| H042 | trap | job nahi chahiye, bas certificate chahiye | certificate_not_received | job_guarantee_question | majority | job_guarantee_question | job_guarantee_question 0.84 | certificate_not_received 0.69 |
| H052 | multi | login nahi ho raha, aur price bhi bata do | price_question | login_issue | majority | price_question | login_issue 0.77 | login_issue 0.91 |
