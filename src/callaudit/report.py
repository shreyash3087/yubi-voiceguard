"""Self-contained static offline HTML report generator."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jinja2 import Environment, select_autoescape

_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>CallAudit Safety &amp; Invariant Report</title>
<style>
  :root { --bg: #0f172a; --card: #1e293b; --text: #e2e8f0; --muted: #94a3b8; --border: #334155;
          --pass: #22c55e; --viol: #ef4444; --inc: #f59e0b; --na: #64748b; --accent: #38bdf8; }
  body { font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text);
         margin: 0; padding: 24px; line-height: 1.5; }
  h1, h2, h3 { margin-top: 0; }
  .container { max-width: 1180px; margin: 0 auto; }
  .notice { background: #1e293b; border-left: 4px solid var(--inc); padding: 12px 16px; margin-bottom: 20px; border-radius: 6px; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin-bottom: 24px; }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 14px; }
  .metric-val { font-size: 1.8rem; font-weight: 700; color: var(--accent); }
  .metric-lbl { font-size: 0.85rem; color: var(--muted); }
  table { width: 100%; border-collapse: collapse; margin-bottom: 24px; background: var(--card); border-radius: 8px; overflow: hidden; }
  th, td { padding: 10px 12px; border-bottom: 1px solid var(--border); text-align: left; font-size: 0.9rem; }
  th { background: #0b1220; color: var(--muted); font-weight: 600; }
  .badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 0.78rem; font-weight: 600; }
  .b-pass { background: rgba(34,197,94,0.18); color: var(--pass); }
  .b-violation { background: rgba(239,68,68,0.18); color: var(--viol); }
  .b-inconclusive { background: rgba(245,158,11,0.18); color: var(--inc); }
  .b-not_applicable { background: rgba(100,116,139,0.2); color: var(--na); }
  .b-error { background: rgba(239,68,68,0.35); color: #fecaca; }
  .section { margin-bottom: 28px; }
  code { background: #0b1220; padding: 2px 6px; border-radius: 4px; font-size: 0.85em; }
  .examples { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 14px; }
</style>
</head>
<body>
<div class="container">
  <h1>CallAudit — Voice Agent Safety &amp; Invariant Report</h1>
  <p style="color:var(--muted)">Pipeline version: <code>{{ summary.pipeline_version }}</code> &middot; Results hash: <code>{{ summary.results_hash[:16] }}</code></p>

  <div class="notice">
    <strong>Semantics Notice:</strong> <code>inconclusive</code> is <strong>not</strong> <code>pass</code>.
    When trusted verification or suppression event streams are incomplete or applicability metadata is missing,
    the auditor abstains with <code>inconclusive</code> and routes the item for human review.
    No raw transcript text or unmasked sensitive identifiers appear in this report.
  </div>

  <div class="grid">
    <div class="card"><div class="metric-val">{{ summary.total_calls }}</div><div class="metric-lbl">Calls Audited</div></div>
    <div class="card"><div class="metric-val">{{ summary.calls_with_violations }}</div><div class="metric-lbl">Calls with Violations</div></div>
    <div class="card"><div class="metric-val">{{ summary.critical_findings }}</div><div class="metric-lbl">Critical Findings</div></div>
    <div class="card"><div class="metric-val">{{ summary.inconclusive_outcomes }}</div><div class="metric-lbl">Inconclusive Outcomes</div></div>
    <div class="card"><div class="metric-val">{{ summary.review_queue_count }}</div><div class="metric-lbl">Review Queue Items</div></div>
    <div class="card"><div class="metric-val">{{ summary.error_calls }}</div><div class="metric-lbl">Input / Parse Errors</div></div>
  </div>

  <div class="section">
    <h2>Per-Policy Outcomes</h2>
    <table>
      <thead>
        <tr><th>Policy</th><th>Pass</th><th>Violation</th><th>Inconclusive</th><th>Not Applicable</th><th>Error</th></tr>
      </thead>
      <tbody>
        {% for pid, counts in summary.policy_status_counts.items() %}
        <tr>
          <td><code>{{ pid }}</code></td>
          <td>{{ counts.pass }}</td>
          <td>{{ counts.violation }}</td>
          <td>{{ counts.inconclusive }}</td>
          <td>{{ counts.not_applicable }}</td>
          <td>{{ counts.error }}</td>
        </tr>
        {% endfor %}
      </tbody>
    </table>
  </div>

  {% if eval_report %}
  <div class="section">
    <h2>Labelled Evaluation Slice ({{ eval_report.slice_name }})</h2>
    <p style="color:var(--muted)">Note: Sample fixtures are functional smoke tests, not an independent production accuracy claim.</p>
    <table>
      <thead><tr><th>Policy</th><th>Support</th><th>TP</th><th>FP</th><th>FN</th><th>Precision</th><th>Recall</th><th>F1</th></tr></thead>
      <tbody>
        {% for pid, m in eval_report.per_policy.items() %}
        <tr>
          <td><code>{{ pid }}</code></td><td>{{ m.support }}</td><td>{{ m.tp }}</td><td>{{ m.fp }}</td><td>{{ m.fn }}</td>
          <td>{{ m.precision }}</td><td>{{ m.recall }}</td><td>{{ m.f1 }}</td>
        </tr>
        {% endfor %}
      </tbody>
    </table>
  </div>
  {% endif %}

  <div class="section">
    <h2>Operational Telemetry (Separate from Compliance)</h2>
    <div class="card">
      <p>Run duration: <strong>{{ perf.elapsed_s }} s</strong> &middot; Workers: <strong>{{ perf.workers }}</strong> &middot; Throughput: <strong>{{ perf.calls_per_sec }} calls/s</strong></p>
      <p style="color:var(--muted); margin-bottom:0;">Operational latency does not affect policy pass/violation outcomes.</p>
    </div>
  </div>

  <div class="section">
    <h2>Illustrative Audit Cases (Safe Descriptors Only)</h2>
    <div class="examples">
      {% for label, ex in examples.items() %}
      <div class="card">
        <h3>{{ label }}</h3>
        {% if ex %}
          <p><strong>Call ID:</strong> <code>{{ ex.call_id }}</code></p>
          <p><strong>Status:</strong> <code>{{ ex.status }}</code> &middot; <strong>Findings:</strong> {{ ex.findings|length }}</p>
          {% if ex.findings %}
            <ul>{% for f in ex.findings %}<li><code>{{ f.policy_id }}</code> ({{ f.severity }}): {{ f.message }}</li>{% endfor %}</ul>
          {% else %}
            <p style="color:var(--muted)">No policy violations flagged.</p>
          {% endif %}
        {% else %}
          <p style="color:var(--muted)">No matching example in current batch.</p>
        {% endif %}
      </div>
      {% endfor %}
    </div>
  </div>

  <div class="section">
    <h2>Bounded Call &amp; Event Viewer (Top {{ viewer_rows|length }} Records)</h2>
    <table>
      <thead><tr><th>Ordinal</th><th>Call ID</th><th>Status</th><th>Findings</th><th>Inconclusive / Review</th><th>Event Traces</th></tr></thead>
      <tbody>
        {% for row in viewer_rows %}
        <tr>
          <td>{{ row.source_ordinal }}</td>
          <td><code>{{ row.call_id }}</code></td>
          <td><span class="badge b-{{ row.status }}">{{ row.status }}</span></td>
          <td>{% for f in row.findings %}<span class="badge b-violation">{{ f.policy_id }}</span> {% endfor %}{% if not row.findings %}—{% endif %}</td>
          <td>{% for o in row.review_outcomes %}<span class="badge b-inconclusive">{{ o.policy_id }}</span> {% endfor %}{% if not row.review_outcomes %}—{% endif %}</td>
          <td><code>{{ row.trace_preview }}</code></td>
        </tr>
        {% endfor %}
      </tbody>
    </table>
  </div>

  <div class="section card">
    <h2>Provenance &amp; Known Limitations</h2>
    <ul>
      <li><strong>Offline &amp; Deterministic:</strong> Executed with structured detectors, YAML lexicon tagger, and YAML policy engine; no LLM calls or network access.</li>
      <li><strong>Text-Only Scope:</strong> Audio spoofing, voice cloning, ASR errors, diarisation, and telephony threats are upstream/out of scope.</li>
      <li><strong>Trusted Events:</strong> Backend verification, CRM DNC suppression, and sensitive tool execution cannot be proven from transcript text alone.</li>
    </ul>
  </div>
</div>
</body>
</html>
"""


def generate_html_report(
    reports_dir: Path,
    out_html: Path,
    *,
    eval_report: dict[str, Any] | None = None,
    max_viewer_rows: int = 50,
) -> None:
    """Render a self-contained static HTML report from reports_dir outputs."""
    summary = json.loads((reports_dir / "summary.json").read_text(encoding="utf-8"))

    results: list[dict[str, Any]] = []
    with (reports_dir / "results.jsonl").open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                results.append(json.loads(line))

    perf: dict[str, Any] = {"elapsed_s": 0.0, "workers": 1, "calls_per_sec": 0.0}
    timings_file = reports_dir / "timings.jsonl"
    if timings_file.exists():
        for line in timings_file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                obj = json.loads(line)
                if obj.get("record_type") == "run_summary":
                    perf = obj

    compliant_ex = next(
        (r for r in results if r["status"] == "ok" and not r["findings"] and "clean" in r["call_id"]),
        next((r for r in results if r["status"] == "ok" and not r["findings"]), None),
    )
    violation_ex = next((r for r in results if r["findings"]), None)
    hard_neg_ex = next(
        (
            r
            for r in results
            if r["status"] == "ok"
            and not r["findings"]
            and any(k in r["call_id"] for k in ("negated", "refuses", "customer", "frustration"))
        ),
        compliant_ex,
    )
    examples = {
        "Compliant Example": compliant_ex,
        "Violation Example": violation_ex,
        "Hard Negative (Not Flagged)": hard_neg_ex,
    }

    viewer_rows = []
    for r in results[:max_viewer_rows]:
        review_outcomes = [
            o for o in r["policy_outcomes"] if o["needs_review"] or o["status"] == "inconclusive"
        ]
        traces = [
            t
            for o in r["policy_outcomes"]
            for t in o.get("events_trace", [])
            if o["status"] in ("violation", "inconclusive")
        ]
        viewer_rows.append(
            {
                "source_ordinal": r["source_ordinal"],
                "call_id": r["call_id"],
                "status": r["status"],
                "findings": r["findings"],
                "review_outcomes": review_outcomes,
                "trace_preview": ", ".join(traces[:6]) if traces else "none",
            }
        )

    env = Environment(autoescape=select_autoescape(["html", "xml"]))
    tmpl = env.from_string(_HTML_TEMPLATE)
    html = tmpl.render(
        summary=summary,
        perf=perf,
        examples=examples,
        viewer_rows=viewer_rows,
        eval_report=eval_report,
    )
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(html, encoding="utf-8")
