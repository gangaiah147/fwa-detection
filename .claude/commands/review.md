---
description: Review the current change or a spec and record findings in the feature's review.md.
argument-hint: <NNN-feature> [spec]
---

Target: $ARGUMENTS

If `spec` is given: critique `specs/<feature>/spec.md` for gaps, conflicts, untestable statements and constitution violations. Fill the spec review checklist and the AI critique table in `review.md`. Do not edit spec.md; propose changes for a person to accept.

Otherwise:
1. Use the **code-reviewer** agent on the current diff (`git diff` plus staged changes).
2. Append each finding to the "Code review findings" table in `specs/<feature>/review.md` with Source = Code Review Agent and Real bug? left blank for a human to fill.
3. Summarize Blockers first.
