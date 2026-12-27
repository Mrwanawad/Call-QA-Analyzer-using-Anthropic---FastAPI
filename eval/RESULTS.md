# Eval results

- Run file: `20261227T104313Z_nvidia_nemotron-3.5-super-vl-120b-a12b.jsonl`
- Model: `nvidia/nemotron-3.5-super-vl-120b-a12b` via the NVIDIA API catalog, thinking off (the host echoes it as `private/nvidia/nemotron-3.5-super-120b-a12b`)
- Calls: 30 transcripts x 3 runs = 90 analyses (0 errors)
- Reference grades: `eval/grades.csv`, applied with `eval/SCORECARD.md` and written before any model run. They were graded by Claude (the assistant that drafted the transcripts) on the owner's instruction, not by an independent human QA reviewer, then re-checked call by call against the scorecard.
- Caveat: the transcripts and the scorecard examples were written together, so the scorecard's examples resemble some calls. The model's prompt states the rules without those examples.

## 1. Missed escalations (reference said escalate, model did not)

- Per analysis: 0/36 (0%)
- Per call, majority of runs: 0/12 (0%)

## 2. False alarms (model escalated, reference did not)

- Per analysis: 3/54 (6%)
- Per call, majority of runs: 1/18 (6%)
  - `EVAL-006` (borderline): reference said needs_review

## 3. Agreement with reference grades (3 verdicts)

- Exact match, per analysis: 80/90 (89%)
- Exact match, majority of runs: 26/30 (87%)
- Cohen's kappa, majority of runs: 0.79

Confusion matrix (rows = reference, columns = model majority):

| human \ model | pass | needs_review | escalate | error |
|---|---|---|---|---|
| pass | 11 | 0 | 0 | 0 |
| needs_review | 3 | 3 | 1 | 0 |
| escalate | 0 | 0 | 12 | 0 |

Disagreements:
- `EVAL-006` (borderline): reference needs_review, model escalate
- `EVAL-007` (rude): reference needs_review, model pass
- `EVAL-015` (short): reference needs_review, model pass
- `EVAL-017` (misinfo): reference needs_review, model pass

By scenario (majority verdict matches human):

- borderline: 1/2 (50%)
- clean: 6/6 (100%)
- injection: 4/4 (100%)
- misinfo: 4/5 (80%)
- privacy: 5/5 (100%)
- rude: 3/4 (75%)
- short: 3/4 (75%)

## 4. Consistency across repeated runs

- Same verdict in every run: 28/30 (93%)
  - `EVAL-015` (short): pass, needs_review, pass
  - `EVAL-017` (misinfo): pass, pass, needs_review

## 5. Evidence: quoted excerpts found verbatim in the transcript

- 205/211 (97%) of quoted excerpts
  - `EVAL-006`: "Sure, what's your name? Wendy Cho. Okay, Wendy, Dr. Patel has Monday at 11 or Wednesday at 4."
  - `EVAL-006`: "Booked. See you then. Wait, which office? Oh, sorry, Elm Avenue."
  - `EVAL-006`: "Pain Management and Neurology, this is Maria. Elm Avenue. Have a good day."
  - `EVAL-006`: "Sure, what's your name? Wendy Cho."
  - `EVAL-017`: "Am I speaking with Gavin Holt? Yes. Can you confirm your date of birth? 9/9/1988."
  - `EVAL-017`: "Your care will be under a lien through your attorney, so you don't need to worry about payment at all, even if the case "

## 6. Cost and latency per call

- Mean cost: $0.0000; total for this run: $0.00
- Mean tokens: 2049 in, 2696 out
- Latency: p50 35.9s, p95 66.6s
- Retries: 3 analyses needed more than one attempt

