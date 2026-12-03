"""Deterministic 100,000-call throughput benchmark (performance only, not accuracy)."""

from __future__ import annotations

import json
import os
import platform
import random
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np

from callaudit.runner import AuditPipeline, run_batch


def generate_throughput_corpus(
    seed_path: Path,
    out_path: Path,
    n_calls: int,
    seed: int = 20261205,
) -> None:
    """Deterministically generate n_calls synthetic JSONL lines from committed seed calls."""
    seed_lines = [
        line for line in seed_path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    if not seed_lines:
        raise ValueError(f"Seed file {seed_path} is empty")
    parsed_seeds = [json.loads(line) for line in seed_lines]

    rng = random.Random(seed)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="\n") as f:
        for i in range(n_calls):
            base = dict(parsed_seeds[rng.randrange(len(parsed_seeds))])
            base["call_id"] = f"bench-{i:06d}"
            f.write(json.dumps(base, separators=(",", ":"), ensure_ascii=False) + "\n")


def run_benchmark(
    n_calls: int = 100_000,
    workers_list: tuple[int, ...] = (1,),
    seed_path: Path = Path("data/sample/calls.jsonl"),
    seed: int = 20261205,
    chunk_size: int = 500,
) -> dict[str, Any]:
    """Run throughput benchmark and collect latency percentiles + environment metadata."""
    pipeline = AuditPipeline.from_configs()
    runs: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        corpus_path = tmp_dir / "bench_calls.jsonl"
        t_gen0 = time.perf_counter()
        generate_throughput_corpus(seed_path, corpus_path, n_calls=n_calls, seed=seed)
        gen_s = round(time.perf_counter() - t_gen0, 3)

        for workers in workers_list:
            out_dir = tmp_dir / f"out_w{workers}"
            t0 = time.perf_counter()
            run_batch(
                corpus_path,
                out_dir,
                pipeline,
                workers=workers,
                chunk_size=chunk_size,
            )
            elapsed_s = time.perf_counter() - t0

            latencies_ms: list[float] = []
            with (out_dir / "timings.jsonl").open("r", encoding="utf-8") as tf:
                for line in tf:
                    obj = json.loads(line)
                    if "total_ms" in obj:
                        latencies_ms.append(float(obj["total_ms"]))

            arr = np.array(latencies_ms, dtype=np.float64)
            runs.append(
                {
                    "n_calls": n_calls,
                    "workers": workers,
                    "chunk_size": chunk_size,
                    "elapsed_s": round(elapsed_s, 3),
                    "calls_per_sec": round(n_calls / max(elapsed_s, 1e-9), 2),
                    "p50_ms": round(float(np.percentile(arr, 50)), 4),
                    "p95_ms": round(float(np.percentile(arr, 95)), 4),
                    "p99_ms": round(float(np.percentile(arr, 99)), 4),
                }
            )

    return {
        "benchmark_type": "synthetic_throughput_only",
        "seed": seed,
        "corpus_gen_s": gen_s,
        "environment": {
            "os": platform.platform(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
            "processor": platform.processor(),
        },
        "runs": runs,
    }
