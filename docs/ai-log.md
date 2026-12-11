# Where AI was wrong (daily log)

| Date | Who | Task | Agent or assistant | What it got wrong | How it was caught | Fix |
|---|---|---|---|---|---|---|
| 2026-12-10 | Claude (assistant) | T011 | AI assistant | Generator planted R3/R7 outliers without checking them against config z thresholds; clean providers also crossed the thresholds, so eval labels for peer rules were wrong. Tests written to the same brief did not catch it. | Code Review Agent measured leave-one-out z over 30 seeds | Peer ground-truth check with derived-seed retry; stricter tests over several seeds |
