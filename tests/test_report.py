"""The eval report: missed escalations and agreement are computed from human grades only."""

import json

from eval.report import build_report, majority


def _row(call_id, run, assessment, verified=True):
    return {
        "call_id": call_id,
        "run": run,
        "ok": True,
        "result": {
            "overall_assessment": assessment,
            "compliance_flags": [{"transcript_excerpt": "x", "excerpt_verified": verified}],
            "usage": {
                "model": "m",
                "latency_ms": 1000.0,
                "cost_usd": 0.05,
                "input_tokens": 10,
                "output_tokens": 10,
                "attempts": 1,
            },
        },
    }


def _write(tmp_path, rows):
    path = tmp_path / "run.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    return path


def test_missed_escalation_false_alarm_and_consistency(tmp_path):
    rows = [
        _row("A", 0, "escalate"),
        _row("A", 1, "needs_review"),  # one missed run, unstable
        _row("B", 0, "escalate"),
        _row("B", 1, "escalate"),  # false alarm
        _row("C", 0, "pass", verified=False),
        _row("C", 1, "pass"),
    ]
    grades = {"A": "escalate", "B": "pass", "C": "pass"}
    report = build_report(_write(tmp_path, rows), grades, {})
    assert "Per analysis: 1/2 (50%)" in report  # missed escalations
    assert "Per call, majority of runs: 0/1 (0%)" in report  # tie resolves to escalate
    assert "`B`" in report.split("## 2.")[1].split("## 3.")[0]
    assert "Same verdict in every run: 2/3 (67%)" in report
    assert "5/6 (83%) of quoted excerpts" in report


def test_grade_metrics_refused_until_every_call_is_graded(tmp_path):
    report = build_report(_write(tmp_path, [_row("A", 0, "pass")]), {"A": ""}, {})
    assert "Not computed" in report
    assert "Missed escalations" not in report


def test_majority_tie_goes_to_the_more_severe_verdict():
    assert majority(["pass", "escalate"]) == "escalate"
    assert majority(["pass", "pass", "needs_review"]) == "pass"
