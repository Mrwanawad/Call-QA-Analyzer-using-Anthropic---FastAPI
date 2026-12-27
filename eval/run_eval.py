"""Run the model over the eval transcripts several times and save every raw result.

    python -m eval.run_eval --repeats 3            # prints the cost estimate and stops
    python -m eval.run_eval --repeats 3 --yes      # spends money: calls the configured provider

Results go to eval/runs/<timestamp>_<model>.jsonl. Score them with:
    python -m eval.report eval/runs/<file>.jsonl
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from app.analyzer import analyze_call, get_provider
from app.config import settings
from app.errors import to_public_error
from app.models import CallTranscriptRequest
from app.pricing import estimate_cost_usd

EVAL_DIR = Path(__file__).resolve().parent
TRANSCRIPTS = sorted((EVAL_DIR / "transcripts").glob("*.json"))

# Rough per-call token profile used only for the up-front estimate (system prompt ~2k tokens,
# transcript ~0.4k, structured output + thinking ~2.5k). The report uses real usage.
EST_INPUT_TOKENS = 2500
EST_OUTPUT_TOKENS = 2500


def load_requests() -> list[CallTranscriptRequest]:
    return [CallTranscriptRequest(**json.loads(p.read_text(encoding="utf-8"))) for p in TRANSCRIPTS]


async def run(repeats: int, out_path: Path) -> None:
    requests = load_requests()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()

    # Hold jobs back here, so the per-call deadline measures the call, not time spent queueing.
    gate = asyncio.Semaphore(settings.max_concurrent_llm_calls)

    async def one(request: CallTranscriptRequest, run_index: int) -> dict:
        try:
            async with gate:
                result = await analyze_call(request)
            return {"call_id": request.call_id, "run": run_index, "ok": True, "result": result.model_dump(mode="json")}
        except Exception as exc:  # recorded, not hidden: errors count against the model in the report
            return {"call_id": request.call_id, "run": run_index, "ok": False, "error": to_public_error(exc).code}

    jobs = [one(r, k) for k in range(repeats) for r in requests]
    done = 0
    with out_path.open("w", encoding="utf-8") as f:
        for coro in asyncio.as_completed(jobs):
            row = await coro
            f.write(json.dumps(row) + "\n")
            done += 1
            print(f"\r{done}/{len(jobs)} calls", end="", flush=True)
    print(f"\nSaved {out_path} in {time.perf_counter() - started:.0f}s")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--yes", action="store_true", help="confirm the spend and call the provider")
    parser.add_argument(
        "--provider",
        help="pin one provider (anthropic, openai, nvidia). Failover is off during eval, so every "
        "number in the report comes from one model.",
    )
    args = parser.parse_args()
    if args.provider:
        settings.llm_provider_chain = args.provider
    elif len(settings.provider_chain()) > 1:
        sys.exit("LLM_PROVIDER_CHAIN has several providers. Pin one with --provider so results are not mixed.")

    provider = get_provider()
    calls = len(TRANSCRIPTS) * args.repeats
    per_call = estimate_cost_usd(provider.model, EST_INPUT_TOKENS, EST_OUTPUT_TOKENS, provider=provider.name) or 0.0
    print(
        f"Provider {provider.name} / {provider.model}: {len(TRANSCRIPTS)} transcripts x {args.repeats} runs = {calls} calls"
    )
    print(f"Estimated cost: ~${per_call * calls:.2f} (about ${per_call:.3f} per call)")
    if provider.name == "fake":
        print("LLM_PROVIDER=fake: results are placeholders, useful only to test the pipeline.")
    if not args.yes:
        print("Dry run. Re-run with --yes to spend.")
        sys.exit(0)

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = EVAL_DIR / "runs" / f"{stamp}_{provider.model.replace('/', '_')}.jsonl"
    asyncio.run(run(args.repeats, out))


if __name__ == "__main__":
    main()
