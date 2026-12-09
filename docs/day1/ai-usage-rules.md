# Team AI usage rules (Day 1 deliverable)

Draft for the team to edit and sign off (task T006).

## What may go into a prompt
- Code, specs, docs and synthetic data from this repo.
- Generic healthcare billing knowledge (CPT structure, scheme definitions).

## What must never go into a prompt
- PHI, real member or patient data, real NPIs, real claims.
- Client names or client-specific configuration.
- Secrets, tokens, passwords or internal URLs.

## How we use the assistant
1. Spec first. Ask the assistant to work from a spec ID, not from a vague request.
2. Give context by pointing at files, not by pasting large blocks.
3. Ask for a plan before code. Approve the plan, then let it implement.
4. Tests come from acceptance criteria (Test Writer Agent) before implementation.
5. Every AI diff gets a human read. The Code Review Agent helps but does not replace that read.
6. Same prompt can give different answers. Re-run tests every time, never trust "it should work".
7. Log notable AI mistakes in `docs/ai-log.md` the same day.

## What the assistant must not do
- Merge, push to `main` or approve its own PR.
- Add LLM calls, API keys or network calls to the product.
- Add deny, hold or approve logic for claims.
- Hard-code thresholds.

## Sign-off

| Name | Team | Date |
|---|---|---|
| | | |
