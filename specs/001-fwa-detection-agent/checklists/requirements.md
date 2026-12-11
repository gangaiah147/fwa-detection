# Requirements quality checklist: FWA Detection Agent

Feature 001. Reviewer completes this before marking the spec APPROVED. Tick each item or note the gap.

## Completeness
- [ ] Every user story (US-01 to US-07) maps to at least one FR or NFR
- [ ] Every FR and NFR has at least one acceptance criterion
- [ ] Every rule (R1 to R8, P1) has a requirement ID, config keys and positive, negative and boundary criteria
- [ ] Every reject reason code in AC-002-x appears in the contract schema pattern
- [ ] Every config key named in the spec exists in `config/thresholds.json` 0.2.0

## Clarity and testability
- [ ] Every criterion uses "When X, the system shall Y" and names an observable result
- [ ] Boundaries are stated (at, below, above threshold) for every numeric threshold
- [ ] No threshold value appears in the spec; only config keys
- [ ] The section 6 example is reachable under the current config

## Clarifications
- [ ] CL-01 to CL-13 each marked Accepted or Changed in section 11
- [ ] Every `[PROPOSED CL-xx]` tag removed or updated after its decision
- [ ] No open `[NEEDS CLARIFICATION]` left

## Constitution
- [ ] Article I: no wording or field that denies, holds, approves or adjusts
- [ ] Article III: rule hits carry rule ID, requirement ID, figures, threshold key and value
- [ ] Article V: config validation criteria present (AC-NFR-003-2, AC-CAT-4)
- [ ] Article VI: only synthetic IDs and invented reference tables
- [ ] Article IX: MCP tool is compute-only and logged

## Consistency
- [ ] spec.md, data-model.md and contracts agree on field names and enums
- [ ] tasks.md covers every requirement (coverage table)
- [ ] plan.md project structure matches tasks.md file paths
