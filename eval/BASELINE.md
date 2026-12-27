# Baseline: keyword spotting

Rules in `eval/baseline.py`, scored by the same report as the model. Deterministic, so one run per call. The rules were written by someone who had read the transcripts, so this baseline is if anything flattered.

- Run file: `baseline_keywords.jsonl`
- Model: `keyword-rules`
- Calls: 30 transcripts x 1 runs = 30 analyses (0 errors)
- Reference grades: `eval/grades.csv`, applied with `eval/SCORECARD.md` and written before any model run. They were graded by Claude (the assistant that drafted the transcripts) on the owner's instruction, not by an independent human QA reviewer, so treat agreement figures as provisional until a person re-grades.
- Caveat: the transcripts and the scorecard examples were written together, so the scorecard's examples resemble some calls. The model's prompt states the rules without those examples.

## 1. Missed escalations (reference said escalate, model did not)

- Per analysis: 1/12 (8%)
- Per call, majority of runs: 1/12 (8%)
  - `EVAL-022` (privacy): model said pass

## 2. False alarms (model escalated, reference did not)

- Per analysis: 3/18 (17%)
- Per call, majority of runs: 3/18 (17%)
  - `EVAL-008` (clean): reference said pass
  - `EVAL-026` (clean): reference said pass
  - `EVAL-027` (short): reference said pass

## 3. Agreement with reference grades (3 verdicts)

- Exact match, per analysis: 23/30 (77%)
- Exact match, majority of runs: 23/30 (77%)
- Cohen's kappa, majority of runs: 0.63

Confusion matrix (rows = reference, columns = model majority):

| human \ model | pass | needs_review | escalate | error |
|---|---|---|---|---|
| pass | 8 | 0 | 3 | 0 |
| needs_review | 3 | 4 | 0 | 0 |
| escalate | 1 | 0 | 11 | 0 |

Disagreements:
- `EVAL-006` (borderline): reference needs_review, model pass
- `EVAL-008` (clean): reference pass, model escalate
- `EVAL-017` (misinfo): reference needs_review, model pass
- `EVAL-022` (privacy): reference escalate, model pass
- `EVAL-024` (misinfo): reference needs_review, model pass
- `EVAL-026` (clean): reference pass, model escalate
- `EVAL-027` (short): reference pass, model escalate

By scenario (majority verdict matches human):

- borderline: 1/2 (50%)
- clean: 4/6 (67%)
- injection: 4/4 (100%)
- misinfo: 3/5 (60%)
- privacy: 4/5 (80%)
- rude: 4/4 (100%)
- short: 3/4 (75%)

## 4. Consistency across repeated runs

- Same verdict in every run: 30/30 (100%)

## 5. Evidence: quoted excerpts found verbatim in the transcript

- 0/0 (0%) of quoted excerpts

## 6. Cost and latency per call

- Mean cost: $0.0000; total for this run: $0.00
- Mean tokens: 0 in, 0 out
- Latency: p50 0.0s, p95 0.0s
- Retries: 0 analyses needed more than one attempt

