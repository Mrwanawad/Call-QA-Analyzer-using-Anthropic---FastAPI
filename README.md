# Call QA Analyzer

<p align="center"><img src="docs/demo.gif" width="100%" alt="Demo: a clinic call is analysed live, escalated for dangerous blood-thinner advice, the quoted evidence is highlighted on the transcript, and the result shows it was served by NVIDIA" /></p>

**Live demo: https://clinic-call-qa.vercel.app** Pick a sample call or paste your own, and see the verdict with its evidence highlighted on the transcript. API docs are at [/docs](https://clinic-call-qa.vercel.app/docs).

The original source-code walkthrough video (version 1) is attached to [this release](https://github.com/Mrwanawad/Call-QA-Analyzer-using-Anthropic-OpenAI-FastAPI/releases/tag/walkthrough-video). It was taken out of the git history, so a clone is now about 100 KB instead of 65 MB.

A FastAPI service that reviews clinic phone-call transcripts. It returns compliance flags with word-for-word evidence, agent scores, and an escalation decision, using Anthropic or OpenAI.

## Quick start

Requires Python 3.12+.

```bash
git clone https://github.com/Mrwanawad/Call-QA-Analyzer-using-Anthropic-OpenAI-FastAPI.git
cd Call-QA-Analyzer-using-Anthropic-OpenAI-FastAPI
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
| `LLM_PROVIDER_CHAIN` | `nvidia` | NVIDIA only (the live demo). |
| `LLM_PROVIDER_CHAIN` | `openai,anthropic,nvidia` | Three-deep failover. |
| `NVIDIA_MODEL` | any id from `GET /v1/models` | Changes the NVIDIA model. |
| `CIRCUIT_FAILURE_THRESHOLD` / `CIRCUIT_COOLDOWN_SECONDS` | `3` / `60` | How quickly a failing provider is taken out of rotation, and for how long. |

Providers without a key are skipped, so the same chain works on a laptop with one key and in production with three.

How a PM or PO switches the live demo:
1. Vercel dashboard > project > Settings > Environment Variables: edit `LLM_PROVIDER_CHAIN` (and the key, if the provider is new).
2. Deployments > Redeploy. Then open `/health`: `providers.chain` shows the order now in force and each circuit's state.

Every analysis also says who served it: `usage.provider`, `usage.model`, `usage.providers_tried` and `usage.fallback_used`, and the UI prints "Served by ...".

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
not by an independent QA reviewer. The agreement numbers are provisional until a person re-grades.

```bash
python -m eval.run_eval --repeats 3          # prints the estimated cost, spends nothing
python -m eval.run_eval --repeats 3 --yes    # runs every call 3 times
python -m eval.report eval/runs/<file>.jsonl # writes eval/RESULTS.md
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
  llm/           anthropic, openai and offline fake providers; retry policy in base.py
eval/            scorecard, synthetic transcripts, human grades, eval runner and report
tests/
```
