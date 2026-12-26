# Call QA Analyzer

A FastAPI service that reviews clinic phone-call transcripts. It returns compliance flags with word-for-word evidence, agent scores, and an escalation decision, using Anthropic or OpenAI.

## Quick start

Requires Python 3.12+.

```bash
git clone https://github.com/Mrwanawad/Call-QA-Analyzer-using-Anthropic---FastAPI.git
cd Call-QA-Analyzer-using-Anthropic---FastAPI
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
uvicorn app.main:app --port 8000
curl -X POST http://localhost:8000/analyze-call \
  -H "Content-Type: application/json" \
  -d @sample_transcripts/problematic_call.json
```

Smoke-check the three original samples against the running server:

```bash
python evaluate.py      # QA_BASE_URL=http://host:port to point elsewhere
```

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
callers who try to instruct the model, and borderline cases. The transcripts were drafted
with an AI assistant. Every verdict in `eval/grades.csv` is filled in by a person reading the
transcript against the scorecard. No model writes the ground truth.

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
  main.py        endpoints, request ids, safe error responses
  analyzer.py    shared provider, concurrency cap, deadline, evidence check
  prompts.py     system prompt (the QA scorecard) and transcript fencing
  evidence.py    verbatim-quote check used by the API and the eval
  errors.py      exception -> public error mapping
  pricing.py     list prices for cost per call
  llm/           anthropic, openai and offline fake providers; retry policy in base.py
eval/            scorecard, synthetic transcripts, human grades, eval runner and report
tests/
```
