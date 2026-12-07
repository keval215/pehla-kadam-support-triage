# Run report

- messages: 200, unique texts: 40
- voters: snap (subq-snap-1.3)
- tau (min model confidence): 0.6, flag-high: 0.8
- questions version: q-83f29835

## Decision status (messages)

| status | messages |
|---|---|
| auto | 167 |
| hard_stop | 33 |

## Reply drafts (messages)

library = situation match >= 0.4; low_match = weaker match (candidate for the LLM step); library_default = no model answer.

| source | messages |
|---|---|
| library | 200 |

## Messages asking two (or more) things

Confidence = models' average yes-probability that the topic is raised. The final label follows the vote; the other topic still needs an answer in the reply.

None detected.

## Accuracy vs hand-labelled gold (unique texts / message-weighted)

Gold = labels written by hand from your agreed defaults (not the grader's labels). The keyword rules were written while looking at this data, so their score is NOT independent.

| source | answered | correct (texts) | correct (messages) |
|---|---|---|---|
| keyword rules | 40/40 | 100.0% | 100.0% |
| snap (all answers) | 40/40 | 100.0% | 100.0% |
| snap (conf >= tau) | 40/40 | 100.0% | 100.0% |
| **final decision (incl. overrides)** | 40/40 | 100.0% | 100.0% |
| final decision before overrides | 40/40 | 100.0% | 100.0% |

## Confidence sweep (accept = not sent to review)

| tau | accepted msgs | accuracy of accepted | to review |
|---|---|---|---|
| 0.5 | 200 | 100.0% | 0 |
| 0.6 | 200 | 100.0% | 0 |
| 0.7 | 200 | 100.0% | 0 |
| 0.8 | 200 | 100.0% | 0 |
| 0.9 | 200 | 100.0% | 0 |

## Pairwise agreement between voters (unique texts where both answered)

| pair | agree | of |
|---|---|---|
| rules vs snap | 100.0% | 40 |
