"""Command-line interface for callaudit."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from callaudit.bench import run_benchmark
from callaudit.datasets.builder import build_unified_dataset
from callaudit.datasets.evaluator import evaluate_unified_benchmark
from callaudit.datasets.generator import generate_synthetic_suite
from callaudit.datasets.importer import import_open_sources
from callaudit.eval import evaluate_results
from callaudit.report import generate_html_report
from callaudit.runner import AuditPipeline, run_batch


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="callaudit", description="Voice Agent Transcript Auditor")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_audit = sub.add_parser("audit", help="Audit a JSONL call transcript file")
    p_audit.add_argument("--input", type=Path, required=True)
    p_audit.add_argument("--out", type=Path, default=Path("build/sample_run"))
    p_audit.add_argument("--workers", type=int, default=1)
    p_audit.add_argument("--chunk-size", type=int, default=250)
    p_audit.add_argument("--lexicon", type=Path, default=Path("configs/lexicon.yaml"))
    p_audit.add_argument("--policies", type=Path, default=Path("configs/policies/default.yaml"))

    p_eval = sub.add_parser("eval", help="Evaluate results.jsonl against gold.jsonl")
    p_eval.add_argument("--results", type=Path, required=True)
    p_eval.add_argument("--gold", type=Path, required=True)

    p_report = sub.add_parser("report", help="Generate self-contained HTML report")
    p_report.add_argument("--in", dest="in_dir", type=Path, default=Path("reports"))
    p_report.add_argument("--out", type=Path, default=Path("reports/report.html"))
    p_report.add_argument("--gold", type=Path, default=None)

    p_bench = sub.add_parser("bench", help="Run synthetic throughput benchmark")
    p_bench.add_argument("--n", type=int, default=100_000)
    p_bench.add_argument("--workers", type=str, default="1")
    p_bench.add_argument("--chunk-size", type=int, default=500)
    p_bench.add_argument("--seed", type=int, default=20261205)

    p_smoke = sub.add_parser("smoke", help="Run full offline sample pipeline (make run)")
    p_smoke.add_argument("--input", type=Path, default=Path("data/sample/calls.jsonl"))
    p_smoke.add_argument("--gold", type=Path, default=Path("data/sample/gold.jsonl"))
    p_smoke.add_argument("--out", type=Path, default=Path("build/sample_run"))

    sub.add_parser("data-import", help="Import open text-only public dataset sources")
    sub.add_parser("data-generate", help="Generate deterministic synthetic gap-fill scenarios")
    sub.add_parser("data-build", help="Normalize, validate, deduplicate, and split unified dataset")
    sub.add_parser("eval-unified", help="Evaluate auditor on the unified benchmark dataset")

    args = parser.parse_args(argv)

    if args.cmd == "audit":
        pipeline = AuditPipeline.from_configs(
            lexicon_path=args.lexicon,
            policies_path=args.policies,
            pipeline_path=None,
        )
        summary = run_batch(
            args.input,
            args.out,
            pipeline,
            lexicon_path=args.lexicon,
            policies_path=args.policies,
            workers=args.workers,
            chunk_size=args.chunk_size,
        )
        print(json.dumps(summary, indent=2))
        return 0

    if args.cmd == "eval":
        report = evaluate_results(args.results, args.gold)
        print(json.dumps(report, indent=2))
        return 0 if not report["mismatches"] else 1

    if args.cmd == "report":
        eval_rep = (
            evaluate_results(args.in_dir / "results.jsonl", args.gold)
            if args.gold is not None and args.gold.exists()
            else None
        )
        generate_html_report(args.in_dir, args.out, eval_report=eval_rep)
        print(f"Report written to {args.out}")
        return 0

    if args.cmd == "bench":
        workers_list = tuple(int(w.strip()) for w in args.workers.split(",") if w.strip())
        res = run_benchmark(
            n_calls=args.n,
            workers_list=workers_list,
            chunk_size=args.chunk_size,
            seed=args.seed,
        )
        print(json.dumps(res, indent=2))
        return 0

    if args.cmd == "smoke":
        pipeline = AuditPipeline.from_configs()
        summary = run_batch(args.input, args.out, pipeline, workers=1)
        eval_rep = evaluate_results(args.out / "results.jsonl", args.gold)
        generate_html_report(args.out, args.out / "report.html", eval_report=None)
        print(
            f"CallAudit smoke run complete: {summary['total_calls']} calls, "
            f"{summary['calls_with_violations']} with violations, "
            f"{summary['inconclusive_outcomes']} inconclusive, "
            f"gold exact_match_rate={eval_rep['exact_match_rate']}"
        )
        print(f"Outputs: {args.out / 'results.jsonl'}, {args.out / 'report.html'}")
        if eval_rep["mismatches"]:
            print("Gold mismatches:", json.dumps(eval_rep["mismatches"], indent=2), file=sys.stderr)
            return 1
        return 0

    if args.cmd == "data-import":
        print(json.dumps(import_open_sources(), indent=2))
        return 0

    if args.cmd == "data-generate":
        recs = generate_synthetic_suite()
        print(f"Generated {len(recs)} synthetic scenarios.")
        return 0

    if args.cmd == "data-build":
        print(json.dumps(build_unified_dataset(), indent=2))
        return 0

    if args.cmd == "eval-unified":
        print(json.dumps(evaluate_unified_benchmark(), indent=2))
        return 0

    return 2
