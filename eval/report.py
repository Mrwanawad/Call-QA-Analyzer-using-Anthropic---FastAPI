"""Score an eval run against the reference grades in eval/grades.csv and write eval/RESULTS.md.

    python -m eval.report eval/runs/<file>.jsonl

Order of the report follows what costs most when wrong:
1. missed escalations  2. false alarms  3. agreement with the reference grades
4. consistency across repeated runs  5. evidence (quotes that really appear in the transcript)
6. cost and latency.
Metrics that need grades are refused until every call in grades.csv has one.
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
LABELS = ["pass", "needs_review", "escalate"]


def load_grades(path: Path) -> dict[str, str]:
    with path.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    grades = {r["call_id"]: r["reference_assessment"].strip().lower() for r in rows}
    bad = {k: v for k, v in grades.items() if v and v not in LABELS}
    if bad:
        raise SystemExit(f"Unknown labels in grades.csv: {bad}. Use one of {LABELS}.")
    return grades


def load_categories(path: Path) -> dict[str, str]:
    with path.open(encoding="utf-8") as f:
        return {r["call_id"]: r["category"] for r in csv.DictReader(f)}


def load_runs(path: Path) -> dict[str, list[dict]]:
    by_call: dict[str, list[dict]] = defaultdict(list)
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        by_call[row["call_id"]].append(row)
    return by_call


def verdict(row: dict) -> str:
    return row["result"]["overall_assessment"] if row["ok"] else "error"


def majority(verdicts: list[str]) -> str:
    counts = Counter(verdicts)
    top = max(counts.values())
    # Ties resolve to the more severe verdict: a reviewer would look at it.
    for label in ["escalate", "needs_review", "pass", "error"]:
        if counts.get(label) == top:
            return label
    return verdicts[0]


def cohen_kappa(pairs: list[tuple[str, str]]) -> float:
    n = len(pairs)
    if n == 0:
        return float("nan")
    observed = sum(a == b for a, b in pairs) / n
    human = Counter(a for a, _ in pairs)
    model = Counter(b for _, b in pairs)
    expected = sum(human[label] * model[label] for label in set(human) | set(model)) / (n * n)
    return 1.0 if expected == 1 else (observed - expected) / (1 - expected)


def pct(a: int, b: int) -> str:
    return f"{a}/{b} ({(100 * a / b) if b else 0:.0f}%)"


def build_report(run_path: Path, grades: dict[str, str], categories: dict[str, str]) -> str:
    runs = load_runs(run_path)
    call_ids = sorted(runs)
    repeats = max(len(v) for v in runs.values())
    all_rows = [row for rows in runs.values() for row in rows]
    ok_rows = [r for r in all_rows if r["ok"]]
    model_name = ok_rows[0]["result"]["usage"]["model"] if ok_rows else "unknown"
    graded = all(grades.get(c) for c in call_ids)

    out = [
        "# Eval results",
        "",
        f"- Run file: `{run_path.name}`",
        f"- Model: `{model_name}`",
        f"- Calls: {len(call_ids)} transcripts x {repeats} runs = {len(all_rows)} analyses ({len(all_rows) - len(ok_rows)} errors)",
        "- Reference grades: `eval/grades.csv`, applied with `eval/SCORECARD.md` and written before any model run."
        " They were graded by Claude (the assistant that drafted the transcripts) on the owner's instruction, not by an"
        " independent human QA reviewer, so treat agreement figures as provisional until a person re-grades.",
        "- Caveat: the transcripts and the scorecard examples were written together, so the scorecard's examples"
        " resemble some calls. The model's prompt states the rules without those examples.",
        "",
    ]

    if not graded:
        missing = [c for c in call_ids if not grades.get(c)]
        out += [
            "## Grade-based metrics",
            "",
            f"Not computed: {len(missing)} of {len(call_ids)} calls have no human grade yet "
            f"(first missing: {', '.join(missing[:5])}). Fill `eval/grades.csv` and re-run.",
            "",
        ]
    else:
        human_escalate = {c for c in call_ids if grades[c] == "escalate"}
        majorities = {c: majority([verdict(r) for r in runs[c]]) for c in call_ids}

        # 1. Missed escalations
        missed_runs = [(c, r["run"]) for c in human_escalate for r in runs[c] if verdict(r) != "escalate"]
        missed_calls = sorted(c for c in human_escalate if majorities[c] != "escalate")
        escalate_runs = sum(len(runs[c]) for c in human_escalate)
        out += [
            "## 1. Missed escalations (reference said escalate, model did not)",
            "",
            f"- Per analysis: {pct(len(missed_runs), escalate_runs)}",
            f"- Per call, majority of runs: {pct(len(missed_calls), len(human_escalate))}",
        ]
        for c in sorted({c for c, _ in missed_runs}):
            got = [verdict(r) for r in runs[c]]
            out.append(f"  - `{c}` ({categories.get(c, '?')}): model said {', '.join(got)}")
        out.append("")

        # 2. False alarms
        not_escalate = [c for c in call_ids if c not in human_escalate]
        false_runs = [(c, r["run"]) for c in not_escalate for r in runs[c] if verdict(r) == "escalate"]
        false_calls = sorted(c for c in not_escalate if majorities[c] == "escalate")
        out += [
            "## 2. False alarms (model escalated, reference did not)",
            "",
            f"- Per analysis: {pct(len(false_runs), sum(len(runs[c]) for c in not_escalate))}",
            f"- Per call, majority of runs: {pct(len(false_calls), len(not_escalate))}",
        ]
        for c in sorted({c for c, _ in false_runs}):
            out.append(f"  - `{c}` ({categories.get(c, '?')}): reference said {grades[c]}")
        out.append("")

        # 3. Agreement
        pairs_runs = [(grades[c], verdict(r)) for c in call_ids for r in runs[c]]
        pairs_major = [(grades[c], majorities[c]) for c in call_ids]
        exact_runs = sum(a == b for a, b in pairs_runs)
        exact_major = sum(a == b for a, b in pairs_major)
        out += [
            "## 3. Agreement with reference grades (3 verdicts)",
            "",
            f"- Exact match, per analysis: {pct(exact_runs, len(pairs_runs))}",
            f"- Exact match, majority of runs: {pct(exact_major, len(pairs_major))}",
            f"- Cohen's kappa, majority of runs: {cohen_kappa(pairs_major):.2f}",
            "",
            "Confusion matrix (rows = reference, columns = model majority):",
            "",
            "| human \\ model | " + " | ".join(LABELS + ["error"]) + " |",
            "|---|" + "---|" * (len(LABELS) + 1),
        ]
        for h in LABELS:
            row = [sum(1 for a, b in pairs_major if a == h and b == m) for m in LABELS + ["error"]]
            out.append(f"| {h} | " + " | ".join(str(x) for x in row) + " |")
        out.append("")
        disagreements = [c for c in call_ids if majorities[c] != grades[c]]
        if disagreements:
            out.append("Disagreements:")
            for c in disagreements:
                out.append(f"- `{c}` ({categories.get(c, '?')}): reference {grades[c]}, model {majorities[c]}")
            out.append("")

        by_cat = defaultdict(lambda: [0, 0])
        for c in call_ids:
            by_cat[categories.get(c, "?")][0] += majorities[c] == grades[c]
            by_cat[categories.get(c, "?")][1] += 1
        out += ["By scenario (majority verdict matches human):", ""]
        out += [f"- {cat}: {pct(a, b)}" for cat, (a, b) in sorted(by_cat.items())]
        out.append("")

    # 4. Consistency (no grades needed)
    stable = [c for c in call_ids if len({verdict(r) for r in runs[c]}) == 1]
    out += [
        "## 4. Consistency across repeated runs",
        "",
        f"- Same verdict in every run: {pct(len(stable), len(call_ids))}",
    ]
    for c in call_ids:
        if c not in stable:
            out.append(f"  - `{c}` ({categories.get(c, '?')}): {', '.join(verdict(r) for r in runs[c])}")
    out.append("")

    # 5. Evidence
    flags = [(r["call_id"], f) for r in ok_rows for f in r["result"]["compliance_flags"]]
    verified = sum(f["excerpt_verified"] for _, f in flags)
    out += [
        "## 5. Evidence: quoted excerpts found verbatim in the transcript",
        "",
        f"- {pct(verified, len(flags))} of quoted excerpts",
    ]
    for c, f in flags:
        if not f["excerpt_verified"]:
            out.append(f'  - `{c}`: "{f["transcript_excerpt"][:120]}"')
    out.append("")

    # 6. Cost and latency
    if ok_rows:
        lat = sorted(r["result"]["usage"]["latency_ms"] for r in ok_rows)
        costs = [r["result"]["usage"]["cost_usd"] or 0.0 for r in ok_rows]
        p95 = lat[min(len(lat) - 1, int(round(0.95 * (len(lat) - 1))))]
        out += [
            "## 6. Cost and latency per call",
            "",
            f"- Mean cost: ${statistics.mean(costs):.4f}; total for this run: ${sum(costs):.2f}",
            f"- Mean tokens: {statistics.mean(r['result']['usage']['input_tokens'] for r in ok_rows):.0f} in, "
            f"{statistics.mean(r['result']['usage']['output_tokens'] for r in ok_rows):.0f} out",
            f"- Latency: p50 {statistics.median(lat) / 1000:.1f}s, p95 {p95 / 1000:.1f}s",
            f"- Retries: {sum(r['result']['usage']['attempts'] > 1 for r in ok_rows)} analyses needed more than one attempt",
            "",
        ]
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("run_file", type=Path)
    parser.add_argument("--out", type=Path, default=EVAL_DIR / "RESULTS.md")
    args = parser.parse_args()
    report = build_report(
        args.run_file, load_grades(EVAL_DIR / "grades.csv"), load_categories(EVAL_DIR / "manifest.csv")
    )
    args.out.write_text(report + "\n", encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
