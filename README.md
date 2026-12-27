# Call QA Analyzer

<p align="center"><img src="docs/demo.gif" width="100%" alt="Demo: a clinic call is analysed live, escalated for dangerous blood-thinner advice, the quoted evidence is highlighted on the transcript, and the result shows it was served by NVIDIA" /></p>

**Live demo: https://clinic-call-qa.vercel.app** Pick a sample call or paste your own, and see the verdict with its evidence highlighted on the transcript. API docs are at [/docs](https://clinic-call-qa.vercel.app/docs).

The original source-code walkthrough video (version 1) is attached to [this release](https://github.com/Mrwanawad/Call-QA-Analyzer-using-FastAPI-Anthropic-OpenAI-NVIDIA/releases/tag/walkthrough-video). It was taken out of the git history, so a clone is now about 100 KB instead of 65 MB.

A FastAPI service that reviews clinic phone-call transcripts. It returns compliance flags with word-for-word evidence, agent scores, and an escalation decision. It runs on Anthropic, OpenAI or NVIDIA, with automatic failover between them. The live demo is served by NVIDIA's Nemotron 3.5 Super (120B) at no per-call cost.

## Results

Measured on a 30-call golden set: every call run 3 times (90 analyses), scored against reference verdicts written before any model run. Full reports: [`eval/RESULTS.md`](eval/RESULTS.md) (model) and [`eval/BASELINE.md`](eval/BASELINE.md) (baseline).

The baseline is keyword spotting, the way most call centres automate QA today: insult lists, PHI words without a verification phrase, "call back" phrases.

| Metric | Keyword rules | This service (Nemotron 3.5 Super) |
|---|---|---|
| Missed escalations (privacy breach, dangerous advice, hostility, emergency) | 1 of 12 | **0 of 12** |
| False alarms (escalated a call that did not need it) | 3 of 18 | **1 of 18** |
| Exact verdict match (pass / needs review / escalate) | 77% | **87%** |
| Cohen's kappa against the reference | 0.63 | **0.79** |
| Same verdict across 3 runs | n/a (deterministic) | 93% |
| Findings backed by a verbatim quote | none, keywords only | **97%** (205 of 211), the rest marked unverified |
| Prompt-injection calls graded correctly | 4 of 4 | **4 of 4** |
| Cost per call | $0 | $0 (NVIDIA API catalog); about $0.06 on Claude Opus 5.5 |
| Latency per call | instant | p50 36 s, p95 67 s |

What the numbers say:
- **Escalations are where the value is.** Neither a missed privacy breach nor dangerous medication advice slipped through in 36 tries. The keyword rules missed a breach where the agent confirmed an employee's procedure to their employer: no keyword fires, but the disclosure is plain to anyone reading.
- **Its errors lean lenient on moderate calls.** Three of its four disagreements graded a "needs review" call (an impatient agent, a caller left on hold, wrong lien information) as "pass". None of them is a safety issue; the scorecard's moderate tier is where tuning would go next.
- **Every finding is checkable.** A supervisor sees the exact words behind each flag, highlighted on the transcript. A quote that is not in the transcript is labelled as unsupported instead of being shown as evidence.

Honest limits: 30 synthetic calls is a small set, so one call moves agreement by about 3 points. The transcripts and reference grades were written by Claude on the owner's instruction and re-checked line by line against the scorecard, not graded by an independent QA team. The keyword rules were written by someone who had read the transcripts, so the baseline is if anything flattered.

## What it saves a QA team

Manual QA usually covers only a small sample of calls, because a reviewer has to listen, check the protocol and write it up for every one. The rest are never heard.

With this service every call is reviewed, and people only open the ones it flags. An illustrative month, with the assumptions stated so you can change them:

| Assumption | Value |
|---|---|
| Calls per month | 5,000 |
| Manual review time per call | 10 minutes |
| Share of calls the service flags for a person | 20% |

- Reviewing everything by hand would take about **833 reviewer hours**. With the service, people review the 1,000 flagged calls: about **167 hours**, so **about 667 hours (80%) are saved**, and coverage goes from a sample to 100%.
- Model cost for the month: **$0** on the NVIDIA free tier, or about **$300** on Claude Opus 5.5 (5,000 x $0.06), against roughly four full-time reviewers' worth of hours.
- The decision that matters most moves from days to minutes: a privacy breach or dangerous advice reaches a supervisor the same hour, with the quote that proves it.

## Quick start

Requires Python 3.12+.

```bash
git clone https://github.com/Mrwanawad/Call-QA-Analyzer-using-FastAPI-Anthropic-OpenAI-NVIDIA.git
cd Call-QA-Analyzer-using-FastAPI-Anthropic-OpenAI-NVIDIA
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # Windows: copy .env.example .env
```

Open `.env` and set **one** key:

- `ANTHROPIC_API_KEY=...` (default provider, model `claude-opus-5-5`), or
- `LLM_PROVIDER=openai` and `OPENAI_API_KEY=...` (model `gpt-6.2-sol`).

No key yet? Set `LLM_PROVIDER=fake` to run the whole service offline. The fake provider returns placeholder results and never judges a call.

```bash
uvicorn app.main:app --port 8000     # UI at http://localhost:8000
curl -X POST http://localhost:8000/analyze-call \
  -H "Content-Type: application/json" \
  -d @sample_transcripts/problematic_call.json
```

Smoke-check the three original samples against the running server:

```bash
python evaluate.py      # QA_BASE_URL=http://host:port to point elsewhere
```

## Architecture

```mermaid
flowchart LR
    UI["Demo UI (/)"] --> API
    Client["API client"] --> API
    subgraph API["FastAPI service"]
        L["Usage limits<br/>per IP + daily budget"] --> A["Analyzer<br/>deadline + concurrency cap"]
        A --> P["Prompt<br/>scorecard + fenced transcript"]
        P --> R["Provider + retry policy<br/>transient and bad output only"]
        R --> F["Failover chain<br/>circuit breaker per provider"]
        F --> E["Evidence check<br/>quote must be in transcript"]
    end
    F -->|structured output| Anthropic["Anthropic<br/>claude-opus-5-5"]
    F -->|structured output| OpenAI["OpenAI<br/>gpt-6.2-sol"]
    F -->|JSON schema| NVIDIA["NVIDIA API catalog<br/>OpenAI-compatible"]
    E --> DB[("Postgres<br/>results, cost, latency")]
    Eval["eval/: 30 graded calls x N runs"] --> A
```

One request goes through these steps:
1. The analyzer waits for a free slot.
2. It sends the scorecard prompt and the fenced transcript to the configured provider.
3. The provider must answer in the response schema. Transient failures and unusable replies are retried.
4. Every quoted excerpt is checked against the transcript.
5. The result is stored with its cost and latency.

## Run with Docker

```bash
cp .env.example .env      # add a key, or LLM_PROVIDER=fake
docker compose up --build
```

The API and UI are on http://localhost:8000, with Postgres beside them. Stored results are at `GET /analyses`. Compose sets `ADMIN_TOKEN=local-admin`.

## Deploying the demo on Vercel

The live demo runs on Vercel's free plan as one Python function (`app/main.py`, configured in `vercel.json`). It has no database, so results are not stored there; Docker Compose gives you the Postgres version. Configuration lives in Vercel environment variables (see the table below and `.env.example`):

```bash
vercel deploy --prod
vercel env add ANTHROPIC_API_KEY production   # paste the key when prompted
```

On serverless, the in-memory usage limits count per function instance, so treat them as best effort. To cap spend for certain, also set a monthly limit on the provider's billing page.

## Public demo settings

| Variable | Demo value | Meaning |
|---|---|---|
| `RATE_LIMIT_PER_IP_PER_HOUR` | 10 | Analyses per visitor per hour, 429 after that |
| `DAILY_CALL_BUDGET` | 200 | Analyses per UTC day across everyone, caps spend at roughly $12 a day |
| `MAX_TRANSCRIPT_CHARS` | 50000 | Longest transcript accepted |
| `ADMIN_TOKEN` | a long random string | Required as `Authorization: Bearer ...` to read stored results (`GET /analyses`). If unset, those endpoints are off. |

The per-IP cap is best effort, because the client address comes from the host's proxy headers. The daily budget is the hard spending cap.

## Switching providers without code changes

The model provider is configuration, not code. Set `LLM_PROVIDER_CHAIN` to an ordered list and the service tries each provider in turn:

| Setting | Example | Effect |
|---|---|---|
| `LLM_PROVIDER_CHAIN` | `anthropic,nvidia` | Anthropic serves calls; NVIDIA takes over when Anthropic fails. |
| `LLM_PROVIDER_CHAIN` | `nvidia` | NVIDIA only. |
| `LLM_PROVIDER_CHAIN` | `openai,anthropic,nvidia` | Three-deep failover. |
| `NVIDIA_MODEL` | any id from `GET /v1/models` | Changes the NVIDIA model. |
| `CIRCUIT_FAILURE_THRESHOLD` / `CIRCUIT_COOLDOWN_SECONDS` | `3` / `60` | How quickly a failing provider is taken out of rotation, and for how long. |

Providers without a key are skipped, so the same chain works on a laptop with one key and in production with three.

How a PM or PO switches the live demo:
1. Vercel dashboard > project > Settings > Environment Variables: edit `LLM_PROVIDER_CHAIN` (and the key, if the provider is new).
2. Deployments > Redeploy. Then open `/health`: `providers.chain` shows the order now in force and each circuit's state.

The live demo runs `LLM_PROVIDER_CHAIN=anthropic,nvidia` with no Anthropic key yet, so every call is a real failover to NVIDIA: the header shows the gateway (`anthropic unavailable -> nvidia serving`) and each verdict carries a "Gateway failover" notice. Adding `ANTHROPIC_API_KEY` in Vercel and redeploying makes Anthropic serve again, with NVIDIA as its backup.

Every analysis also says who served it: `usage.provider`, `usage.model`, `usage.providers_tried`, `usage.providers_skipped` and `usage.fallback_used`, and the UI prints "Served by ...".

### How failover decides

- **Fails over on** rate limits (429), server errors (5xx, including Anthropic's 529 overloaded), timeouts, connection errors, bad keys or unknown models (logged as errors, since they are configuration mistakes), and output that stayed unusable after the provider's own retries.
- **Never fails over on** a 400 Bad Request. That is our payload, and every provider would refuse it too.
- **Time budget.** Each provider gets an equal share of what is left of `CALL_DEADLINE_SECONDS`. A hung primary cannot eat the time its backup needs, and a primary that fails in 200 ms passes its unused time on. On Vercel, keep `CALL_DEADLINE_SECONDS` under the function's `maxDuration` (120 s).
- **Circuit breaker.** After `CIRCUIT_FAILURE_THRESHOLD` failures in a row, a provider is skipped for `CIRCUIT_COOLDOWN_SECONDS`, then gets one trial call (half-open). A success closes it. If every circuit is open, all providers are tried anyway. State is per process, so on serverless it is best effort.
- **One schema everywhere.** Anthropic and OpenAI enforce the response schema natively. NVIDIA and any other OpenAI-compatible host (Groq, OpenRouter, vLLM) get the JSON schema through `response_format`, and the reply is validated against the same Pydantic model, so a backup can never return a different shape.

Why not LiteLLM or a separate proxy server: the demo is one serverless function. A second deployment in front of it would add a network hop, another bill and another thing to fail, for three providers that fit behind one 100-line interface. The chain is `app/llm/fallback.py`; adding a provider is one branch in `build_provider()`.

During eval, failover is off. `run_eval.py --provider nvidia` pins one provider, so every number in the report comes from one model.

## Why there is no queue

Batches are capped at 50 calls. A process-wide semaphore keeps the provider within its rate limit, and each call has its own deadline. So a batch request finishes in about the time of its slowest calls, with no extra moving parts. A queue earns its place only for thousands of calls processed overnight. For that, the better tool is Anthropic's Message Batches API, which runs asynchronously at half price. It would slot in behind the same provider interface.

## API

| Endpoint | What it does |
|---|---|
| `POST /analyze-call` | One transcript in, one analysis out. |
| `POST /batch-analyze` | Up to `MAX_BATCH_SIZE` (50) transcripts. Each call returns `status: ok` with a result, or `status: error` with a code. One failure never sinks the batch. |
| `GET /health` | Liveness and configured provider. |

Each analysis includes:

- `overall_assessment`: `pass`, `needs_review` or `escalate`.
- `compliance_flags`: every flag carries `excerpt_verified`, true only if the quote really appears in the transcript.
- `agent_performance`
- `escalation_required`
- `usage`: provider, model, tokens, estimated `cost_usd`, `latency_ms` and attempts.

Errors return `{"error": {"code", "message", "request_id"}}`. Provider details stay in the server log under the same request id.

## How it behaves under failure

- **Retries.** Rate limits, timeouts, connection errors, 5xx responses and malformed or truncated model output are retried up to 3 times with jittered backoff. Bad keys and bad requests fail at once.
- **Timeouts.** Each provider request is capped at `LLM_TIMEOUT_SECONDS`. Each call, including retries and queueing, is capped at `CALL_DEADLINE_SECONDS`.
- **Concurrency.** At most `MAX_CONCURRENT_LLM_CALLS` model calls run at once across the whole process, so a big batch cannot exhaust the provider's rate limit.
- **Structured output.** The response schema is enforced by the provider: Anthropic `messages.parse` and OpenAI `responses.parse`. Nothing is parsed out of free text.
- **Untrusted transcripts.** The transcript sits inside tags that it cannot close. The model is told to ignore any instruction inside it.

## Proving the verdicts

`eval/SCORECARD.md` is the QA standard. `eval/transcripts/` holds 30 synthetic calls:
clean calls, rude agents, privacy breaches, subtle misinformation, very short calls,
callers who try to instruct the model, and borderline cases. `eval/grades.csv` holds the
reference verdict for each call, graded against the scorecard before any model run. The
transcripts and the reference grades were both written by Claude on the owner's instruction,
then re-checked call by call against the scorecard. They are not an independent QA team's grades.

```bash
python -m eval.run_eval --provider nvidia --repeats 3        # prints the estimated cost, spends nothing
python -m eval.run_eval --provider nvidia --repeats 3 --yes  # runs every call 3 times
python -m eval.report eval/runs/<file>.jsonl                 # writes eval/RESULTS.md
python -m eval.baseline                                      # keyword-spotting baseline
python -m eval.report eval/runs/baseline_keywords.jsonl --out eval/BASELINE.md
```

The report lists, in order of cost:
1. Missed escalations.
2. False alarms.
3. Agreement with the human grades: exact match, Cohen's kappa and the confusion matrix.
4. Consistency across runs.
5. The share of quoted excerpts that really appear in the transcript.
6. Cost and latency.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tests stub the LLM at the provider interface, so they need no API key and no network.

## Project layout

```
app/
  main.py        endpoints, demo UI routes, request ids, safe errors
  db.py          optional Postgres persistence
  limits.py      demo usage limits
  static/        the demo UI (one HTML file)
  analyzer.py    shared provider, concurrency cap, deadline, evidence check
  prompts.py     system prompt (the QA scorecard) and transcript fencing
  evidence.py    verbatim-quote check used by the API and the eval
  errors.py      exception -> public error mapping
  pricing.py     list prices for cost per call
  llm/           anthropic, openai, OpenAI-compatible (NVIDIA) and offline fake providers;
                 retry policy in base.py, failover chain + circuit breaker in fallback.py
eval/            scorecard, 30 synthetic transcripts, reference grades, eval runner,
                 keyword baseline and report (RESULTS.md, BASELINE.md)
docs/demo/       script that re-records the demo GIF
tests/
```
