# Quickstart: CI AI review

## 1. Set the API key (a person, once)

Never paste the key into chat, a file or a commit. Run this in your own terminal. `gh` prompts for the value and stores it encrypted in GitHub:

```bash
gh secret set GROQ_API_KEY --repo gangaiah147/fwa-detection
```

Check that it exists (the value is never shown):

```bash
gh secret list --repo gangaiah147/fwa-detection
```

Before the first run, confirm that your organization approves sending this repo's diffs to Groq (spec 005 section 5). Do both of these **before** 005 is merged to `main`: without the key every AI review exits 5 and every PR's `Review gate` fails.

Set a spend limit on the key in the Groq console, and rotate it after the POC. Anyone with push access can open a PR that edits the workflow and reads the key (spec 005 section 5).

## 2. When it runs

The `AI review` job runs on every PR from a branch of this repo, on open, reopen, new commits and "ready for review". It runs the reviewer code from the PR's **base** branch, so it starts working on PRs opened after spec 005 is merged into that base.

## 3. Read the result

| You see | Meaning | What to do |
|---|---|---|
| Review "CI AI review (...): CLEAN" and both checks green | No P0 or P1 finding | A person reviews and merges |
| Label `ai-blocked`, `AI review` green, `Review gate` red | A P0 or P1 finding, or the diff was too long to review whole | Fix and push. The review reruns and removes the label when clean |
| `AI review` red, no new review | LLM or GitHub call failed (exit 2, 4 or 5). See the job log | Re-run the whole workflow run from the Actions tab |
| `Review gate` red saying no AI review on the head commit | A label changed before the latest commit was reviewed | Re-run the workflow run for the latest commit, or push again |
| `ai-blocked` on a finding you judge a false alarm | | Remove the label by hand. The label change starts a new `Review gate` run, which passes if the head commit's AI review completed. Record why in the feature's `review.md` |

## 4. Run it locally (optional)

```bash
export GROQ_API_KEY=...   # in your shell only
python3 tools/ci_review.py --repo gangaiah147/fwa-detection --pr <N> --dry-run
```

`--dry-run` prints the review it would post and changes nothing on GitHub.

## 5. Change model or limits

Edit the `ci_review` object in `.claude/deliver.json` (model, endpoint, `max_diff_chars`, `exclude_paths`, label). Any OpenAI-compatible chat endpoint works.
