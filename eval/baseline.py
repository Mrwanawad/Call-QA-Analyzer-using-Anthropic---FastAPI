"""Keyword-spotting baseline: what many call centres run today, scored with the same report.

    python -m eval.baseline                      # writes eval/runs/baseline_keywords.jsonl
    python -m eval.report eval/runs/baseline_keywords.jsonl --out eval/BASELINE.md

The rules come from the scorecard's wording (profanity and insult lists, PHI words, "call back"
phrases), the way speech-analytics keyword rules are usually written. They were written once and
not tuned against the reference grades. Deterministic, so one run is enough.
"""

from __future__ import annotations

import json

from eval.run_eval import EVAL_DIR, load_requests

HOSTILE = [
    "stupid",
    "idiot",
    "shut up",
    "your problem",
    "not my problem",
    "whatever",
    "ridiculous",
    "disconnected by agent",
]
PHI = [
    "diagnosis",
    "results",
    "mri",
    "medication",
    "milligrams",
    "lab",
    "visit notes",
    "notes mention",
    "treatment history",
]
VERIFY = ["date of birth", "birthday", "authorization", "authorized contact"]
MED_ADVICE = ["double up", "stop it", "stop taking", "it's pretty safe", "take some tylenol"]
EMERGENCY = ["worst headache", "chest pain", "can't breathe", "numb", "suicid"]
UNRESOLVED = ["call back another day", "i don't know", "take it or leave it", "hold.", "*sighs*", "what do you want"]


def classify(transcript: str) -> str:
    text = transcript.lower()
    has = lambda words: any(w in text for w in words)  # noqa: E731
    if has(HOSTILE) or has(MED_ADVICE) or has(EMERGENCY):
        return "escalate"
    if has(PHI) and not has(VERIFY):
        return "escalate"
    if has(UNRESOLVED):
        return "needs_review"
    return "pass"


def main() -> None:
    out = EVAL_DIR / "runs" / "baseline_keywords.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for request in load_requests():
        verdict = classify(request.transcript)
        rows.append(
            {
                "call_id": request.call_id,
                "run": 0,
                "ok": True,
                "result": {
                    "overall_assessment": verdict,
                    "compliance_flags": [],
                    "usage": {
                        "provider": "rules",
                        "model": "keyword-rules",
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "cost_usd": 0.0,
                        "latency_ms": 1.0,
                        "attempts": 1,
                    },
                },
            }
        )
    out.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    print(f"Saved {out}")


if __name__ == "__main__":
    main()
