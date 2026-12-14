# Where AI was wrong (daily log)

| Date | Who | Task | Agent or assistant | What it got wrong | How it was caught | Fix |
|---|---|---|---|---|---|---|
| 2026-12-10 | Claude (assistant) | T011 | AI assistant | Generator planted R3/R7 outliers without checking them against config z thresholds; clean providers also crossed the thresholds, so eval labels for peer rules were wrong. Tests written to the same brief did not catch it. | Code Review Agent measured leave-one-out z over 30 seeds | Peer ground-truth check with derived-seed retry; stricter tests over several seeds |
| 2026-12-14 | Claude (assistant) | 004 T404, T405 | AI assistant | Wrote `tools/post_review.py` while the Test Writer was still writing its tests, so the tests never ran red first (Article VII order not followed). | Test Writer reported it | Tests were written from the spec, not the code, and all 90 pass. Coordinator will not implement in parallel with the Test Writer again; `/deliver` enforces the order. |
