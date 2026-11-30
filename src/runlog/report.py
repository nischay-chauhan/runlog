"""Self-contained HTML report rendering."""

from __future__ import annotations

import html
import json
from collections.abc import Mapping, Sequence
from typing import Any

from runlog.cassette import Cassette, Step
from runlog.insights import (
    CaseInsights,
    InsightFinding,
    StepInsight,
    analyze_cassette,
    analyze_suite,
)
from runlog.pricing import ModelPricing


def _pretty(value: Any) -> str:
    return html.escape(json.dumps(value, indent=2, ensure_ascii=False, default=str))


def _format_kb(num_bytes: int) -> str:
    return f"{num_bytes / 1024:.1f} KB" if num_bytes >= 1024 else f"{num_bytes} B"


def _render_timeline_bar(insights: CaseInsights) -> str:
    if insights.total_duration_ms <= 0 or not insights.steps:
        return ""
    total = insights.total_duration_ms
    segments: list[str] = []
    for step in insights.steps:
        width = max(1.5, (step.duration_ms / total) * 100.0)
        title = html.escape(
            f"#{step.index} {step.type}:{step.name} — {step.duration_ms:.1f} ms "
            f"({step.duration_pct:.1f}%)"
        )
        segments.append(
            f'<div class="seg {step.type}" style="width:{width:.2f}%" title="{title}"></div>'
        )
    if insights.overhead_duration_ms > 0:
        oh_pct = (insights.overhead_duration_ms / total) * 100.0
        if oh_pct >= 1.0:
            title = html.escape(
                f"Agent/framework overhead — {insights.overhead_duration_ms:.1f} ms ({oh_pct:.1f}%)"
            )
            segments.append(
                f'<div class="seg overhead" style="width:{oh_pct:.2f}%" title="{title}"></div>'
            )
    return f"""
  <section class="panel">
    <div class="panel-head">
      <h3>Execution latency breakdown</h3>
      <span class="legend">
        <i class="dot llm"></i>LLM ({insights.llm_duration_ms:.0f} ms)
        <i class="dot tool"></i>Tool ({insights.tool_duration_ms:.0f} ms)
        <i class="dot overhead"></i>Overhead ({insights.overhead_duration_ms:.0f} ms)
      </span>
    </div>
    <div class="timeline-bar">{"".join(segments)}</div>
  </section>"""


def _render_token_chart(insights: CaseInsights) -> str:
    llm_steps = [
        s for s in insights.steps if s.type == "llm" and (s.input_tokens or s.output_tokens)
    ]
    if len(llm_steps) < 2:
        return ""
    max_tokens = max(s.input_tokens + s.output_tokens for s in llm_steps)
    if max_tokens <= 0:
        return ""

    width = 680
    height = 140
    pad_left = 44
    pad_bottom = 26
    plot_w = width - pad_left - 16
    plot_h = height - pad_bottom - 14
    slot_w = plot_w / len(llm_steps)
    bar_w = max(12.0, min(48.0, slot_w * 0.55))

    bars: list[str] = []
    for idx, step in enumerate(llm_steps):
        x = pad_left + idx * slot_w + (slot_w - bar_w) / 2
        in_h = (step.input_tokens / max_tokens) * plot_h
        out_h = (step.output_tokens / max_tokens) * plot_h
        y_out = 14 + plot_h - out_h
        y_in = y_out - in_h
        label = html.escape(f"#{step.index}")
        tip = html.escape(
            f"Step #{step.index} {step.name}: {step.input_tokens} in + {step.output_tokens} out"
        )
        bars.append(
            f"<g><title>{tip}</title>"
            f'<rect x="{x:.1f}" y="{y_in:.1f}" width="{bar_w:.1f}" height="{in_h:.1f}" '
            f'rx="3" fill="#7c3aed" opacity="0.85"/>'
            f'<rect x="{x:.1f}" y="{y_out:.1f}" width="{bar_w:.1f}" height="{out_h:.1f}" '
            f'rx="3" fill="#0d9488" opacity="0.9"/>'
            f'<text x="{x + bar_w / 2:.1f}" y="{height - 8}" text-anchor="middle" '
            f'font-size="11" fill="currentColor" opacity="0.7">{label}</text></g>'
        )

    growth = (
        f" · {insights.context_growth_factor:.1f}x context growth"
        if insights.context_growth_factor is not None
        else ""
    )
    return f"""
  <section class="panel">
    <div class="panel-head">
      <h3>Token trajectory across LLM turns{html.escape(growth)}</h3>
      <span class="legend">
        <i class="dot llm"></i>Input tokens
        <i class="dot tool"></i>Output tokens
      </span>
    </div>
    <svg viewBox="0 0 {width} {height}" class="chart" role="img" aria-label="Token growth chart">
      <line x1="{pad_left}" y1="{14 + plot_h}" x2="{width - 16}" y2="{14 + plot_h}"
            stroke="currentColor" opacity="0.2"/>
      <text x="{pad_left - 6}" y="20" text-anchor="end" font-size="10"
            fill="currentColor" opacity="0.6">{max_tokens}</text>
      <text x="{pad_left - 6}" y="{14 + plot_h}" text-anchor="end" font-size="10"
            fill="currentColor" opacity="0.6">0</text>
      {"".join(bars)}
    </svg>
  </section>"""


def _render_findings(findings: Sequence[InsightFinding]) -> str:
    if not findings:
        return """
  <section class="panel ok-panel">
    <h3>Insights</h3>
    <p class="ok-msg">No behavioral warnings, duplicate calls, or payload anomalies detected.</p>
  </section>"""

    items = []
    for finding in findings:
        step_ref = f" (step #{finding.step_index})" if finding.step_index is not None else ""
        items.append(
            f"""<li class="finding {finding.severity}">
        <span class="sev-badge {finding.severity}">{finding.severity}</span>
        <div>
          <strong>{html.escape(finding.title)}{html.escape(step_ref)}</strong>
          <div class="finding-detail">{html.escape(finding.detail)}</div>
        </div>
      </li>"""
        )
    return f"""
  <section class="panel">
    <h3>Insights &amp; diagnostics ({len(findings)})</h3>
    <ul class="findings">{"".join(items)}</ul>
  </section>"""


def _render_step(step: Step, info: StepInsight) -> str:
    tokens = ""
    if info.input_tokens or info.output_tokens:
        delta = (
            f" ({info.context_delta_tokens:+d})"
            if info.context_delta_tokens is not None and info.context_delta_tokens != 0
            else ""
        )
        tokens = f"{info.input_tokens}→{info.output_tokens} tok{delta}"
    cost_label = f"${info.cost_usd:.4f}" if info.cost_usd else ""
    if cost_label and info.cost_estimated:
        cost_label += " est"

    badges: list[str] = []
    if info.model:
        badges.append(f'<span class="pill">{html.escape(info.model)}</span>')
    if info.finish_reason and info.finish_reason != "stop":
        badges.append(f'<span class="pill warn">{html.escape(info.finish_reason)}</span>')
    if info.duplicate_of is not None:
        badges.append(f'<span class="pill warn">dup of #{info.duplicate_of}</span>')
    if step.error:
        badges.append('<span class="pill err">error</span>')

    has_warn = (
        info.duplicate_of is not None
        or step.error is not None
        or (info.finish_reason in ("length", "max_tokens", "incomplete"))
    )
    meta = " · ".join(
        part
        for part in (
            f"{step.duration_ms:.0f} ms ({info.duration_pct:.0f}%)",
            tokens,
            cost_label,
            _format_kb(info.total_bytes),
        )
        if part
    )
    error_block = (
        f'<div class="error-box"><h4>Error</h4><pre>{html.escape(step.error)}</pre></div>'
        if step.error
        else ""
    )
    return f"""
    <details class="step-card" data-type="{step.type}" data-warn="{str(has_warn).lower()}">
      <summary>
        <span class="idx">#{step.index}</span>
        <span class="badge {step.type}">{step.type}</span>
        <span class="name">{html.escape(step.name)}</span>
        {"".join(badges)}
        <span class="meta">{html.escape(meta)}</span>
      </summary>
      {error_block}
      <div class="grid">
        <div>
          <h4>Request ({_format_kb(info.request_bytes)})</h4>
          <pre>{_pretty(step.request)}</pre>
        </div>
        <div>
          <h4>Response ({_format_kb(info.response_bytes)})</h4>
          <pre>{_pretty(step.response)}</pre>
        </div>
      </div>
    </details>"""


_COMMON_CSS = """
  :root {
    color-scheme: light dark;
    --muted: #6b7280; --line: #d1d5db; --bg: #ffffff; --fg: #111827;
    --card: #f9fafb; --warn: #d97706; --err: #dc2626; --ok: #059669;
    --llm: #7c3aed; --tool: #0d9488; --overhead: #9ca3af;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --muted: #9ca3af; --line: #374151; --bg: #0b0f19; --fg: #f3f4f6;
      --card: #111827; --warn: #f59e0b; --err: #f87171; --ok: #34d399;
    }
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 2rem; background: var(--bg); color: var(--fg);
    font: 15px/1.5 ui-sans-serif, system-ui, -apple-system, sans-serif;
  }
  main { max-width: 1120px; margin: 0 auto; }
  h1 { margin: 0 0 .25rem; font-size: 1.6rem; }
  h3 { margin: 0 0 .75rem; font-size: 1rem; }
  .sub { color: var(--muted); margin-bottom: 1.25rem; }
  .stats {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
    gap: 1rem; padding: 1rem 1.25rem; background: var(--card);
    border: 1px solid var(--line); border-radius: .75rem; margin-bottom: 1.25rem;
  }
  .stat b { display: block; font-size: 1.15rem; }
  .stat span {
    color: var(--muted); font-size: .78rem;
    text-transform: uppercase; letter-spacing: .05em;
  }
  .panel {
    border: 1px solid var(--line); border-radius: .75rem;
    padding: 1rem 1.25rem; margin-bottom: 1.25rem; background: var(--card);
  }
  .panel-head {
    display: flex; flex-wrap: wrap; align-items: center;
    justify-content: space-between; gap: .5rem; margin-bottom: .65rem;
  }
  .panel-head h3 { margin: 0; }
  .legend {{
    font-size: .8rem; color: var(--muted); display: flex; align-items: center; gap: .75rem;
  }}
  .dot {{
    display: inline-block; width: .6rem; height: .6rem;
    border-radius: 99px; margin-right: .25rem;
  }}
  .dot.llm { background: var(--llm); } .dot.tool { background: var(--tool); }
  .dot.overhead { background: var(--overhead); }
  .timeline-bar {
    display: flex; height: 14px; border-radius: 7px; overflow: hidden;
    background: color-mix(in srgb, var(--line) 35%, transparent); gap: 2px;
  }
  .seg.llm { background: var(--llm); } .seg.tool { background: var(--tool); }
  .seg.overhead { background: var(--overhead); opacity: .65; }
  .chart { width: 100%; max-height: 160px; display: block; }
  .findings { list-style: none; padding: 0; margin: 0; display: grid; gap: .6rem; }
  .finding { display: flex; gap: .65rem; align-items: flex-start; font-size: .92rem; }
  .finding-detail { color: var(--muted); font-size: .85rem; }
  .sev-badge {
    font-size: .7rem; text-transform: uppercase; letter-spacing: .05em;
    padding: .15rem .45rem; border-radius: .35rem; border: 1px solid var(--line);
    flex-shrink: 0; margin-top: .15rem;
  }
  .sev-badge.warning { color: var(--warn); border-color: var(--warn); }
  .sev-badge.info { color: var(--muted); }
  .ok-msg { margin: 0; color: var(--ok); font-size: .92rem; }
  .controls {
    display: flex; flex-wrap: wrap; gap: .5rem; align-items: center;
    margin-bottom: .9rem;
  }
  .btn {
    border: 1px solid var(--line); background: var(--card); color: var(--fg);
    border-radius: .45rem; padding: .35rem .7rem; font-size: .85rem; cursor: pointer;
  }
  .btn.active { border-color: var(--llm); color: var(--llm); font-weight: 600; }
  .search {
    margin-left: auto; border: 1px solid var(--line); background: var(--bg); color: var(--fg);
    border-radius: .45rem; padding: .35rem .7rem; font-size: .85rem; min-width: 210px;
  }
  details {
    border: 1px solid var(--line); border-radius: .75rem;
    margin-bottom: .75rem; overflow: hidden;
  }
  summary {
    display: flex; flex-wrap: wrap; align-items: center; gap: .55rem;
    padding: .8rem 1rem; cursor: pointer;
  }
  summary:hover { background: color-mix(in srgb, var(--line) 25%, transparent); }
  .idx { color: var(--muted); font-variant-numeric: tabular-nums; min-width: 2.3rem; }
  .badge {
    font-size: .7rem; text-transform: uppercase; letter-spacing: .06em;
    padding: .15rem .45rem; border-radius: .35rem; border: 1px solid var(--line);
  }
  .badge.llm { color: var(--llm); } .badge.tool { color: var(--tool); }
  .pill {
    font-size: .72rem; padding: .1rem .45rem; border-radius: 99px;
    border: 1px solid var(--line); color: var(--muted);
  }
  .pill.warn { color: var(--warn); border-color: var(--warn); }
  .pill.err { color: var(--err); border-color: var(--err); }
  .name { font-weight: 600; }
  .meta { margin-left: auto; color: var(--muted); font-size: .84rem; }
  .grid {
    display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: 1rem; padding: 0 1rem 1rem;
  }
  .grid > div { min-width: 0; }
  @media (max-width: 760px) {
    .grid { grid-template-columns: 1fr; }
    .search { margin-left: 0; width: 100%; }
  }
  h4 {
    margin: .5rem 0 .35rem; font-size: .8rem;
    text-transform: uppercase; color: var(--muted);
  }
  pre {
    margin: 0; padding: .8rem; overflow: auto; border: 1px solid var(--line);
    border-radius: .5rem; font-size: .82rem; max-height: 24rem;
    white-space: pre-wrap; overflow-wrap: anywhere;
  }
  .error-box { padding: 0 1rem .5rem; }
  .error-box pre { border-color: var(--err); color: var(--err); }
  .output { margin-top: 1.5rem; }
  table { width: 100%; border-collapse: collapse; font-size: .9rem; }
  th, td { text-align: left; padding: .55rem .6rem; border-bottom: 1px solid var(--line); }
  th { font-size: .78rem; text-transform: uppercase; color: var(--muted); letter-spacing: .04em; }
"""


def render_html(
    cassette: Cassette,
    *,
    warn_cassette_kb: int = 256,
    pricing_overrides: Mapping[str, ModelPricing] | None = None,
) -> str:
    """Render a cassette as one portable HTML file with diagnostics and charts."""

    insights = analyze_cassette(
        cassette,
        warn_cassette_kb=warn_cassette_kb,
        pricing_overrides=pricing_overrides,
    )
    steps_html = "\n".join(
        _render_step(step, info) for step, info in zip(cassette.steps, insights.steps, strict=True)
    )
    output = _pretty(cassette.output)
    input_block = (
        f'<section class="panel"><h4>Case input</h4><pre>{_pretty(cassette.input)}</pre></section>'
        if cassette.input is not None
        else ""
    )
    git_note = f" · git {html.escape(cassette.git_sha)}" if cassette.git_sha else ""
    models_note = (
        f" · models: {html.escape(', '.join(insights.models_used))}" if insights.models_used else ""
    )
    cost_sub = "cost (est.)" if insights.cost_is_estimated else "cost"
    growth_stat = (
        f'<div class="stat"><b>{insights.context_growth_factor:.1f}x</b>'
        "<span>context growth</span></div>"
        if insights.context_growth_factor is not None
        else ""
    )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Runlog — {html.escape(cassette.case)}</title>
<style>{_COMMON_CSS}</style>
</head>
<body>
<main>
  <h1>{html.escape(cassette.case)}</h1>
  <div class="sub">Recorded {cassette.created_at.isoformat()}{git_note}{models_note}</div>
  <section class="stats">
    <div class="stat">
      <b>{insights.steps_total}</b>
      <span>steps ({insights.llm_steps} llm / {insights.tool_steps} tool)</span>
    </div>
    <div class="stat">
      <b>{insights.total_input_tokens}→{insights.total_output_tokens}</b>
      <span>tokens</span>
    </div>
    <div class="stat"><b>{insights.total_duration_ms:.0f} ms</b><span>duration</span></div>
    <div class="stat"><b>${insights.effective_cost_usd:.4f}</b><span>{cost_sub}</span></div>
    <div class="stat"><b>{_format_kb(insights.payload_bytes)}</b><span>cassette size</span></div>
    {growth_stat}
  </section>
  {_render_timeline_bar(insights)}
  {_render_token_chart(insights)}
  {_render_findings(insights.findings)}
  {input_block}
  <div class="controls">
    <button class="btn active" data-filter="all" type="button">All ({insights.steps_total})</button>
    <button class="btn" data-filter="llm" type="button">LLM ({insights.llm_steps})</button>
    <button class="btn" data-filter="tool" type="button">Tool ({insights.tool_steps})</button>
    <button class="btn" data-filter="warn" type="button">Warnings</button>
    <button class="btn" id="toggle-all" type="button">Expand all</button>
    <input class="search" id="step-search" type="search" placeholder="Filter steps by text...">
  </div>
  <div id="steps-container">
    {steps_html}
  </div>
  <section class="output">
    <h4>Final output</h4>
    <pre>{output}</pre>
  </section>
</main>
<script>
(() => {{
  const cards = Array.from(document.querySelectorAll('.step-card'));
  const buttons = Array.from(document.querySelectorAll('[data-filter]'));
  const search = document.getElementById('step-search');
  const toggleBtn = document.getElementById('toggle-all');
  let activeFilter = 'all';
  let expanded = false;

  function apply() {{
    const q = (search.value || '').toLowerCase();
    cards.forEach((card) => {{
      const kind = card.getAttribute('data-type');
      const warn = card.getAttribute('data-warn') === 'true';
      const matchesFilter = activeFilter === 'all' || (
        activeFilter === 'warn' ? warn : kind === activeFilter
      );
      const matchesText = !q || card.textContent.toLowerCase().includes(q);
      card.style.display = matchesFilter && matchesText ? '' : 'none';
    }});
  }}

  buttons.forEach((btn) => {{
    btn.addEventListener('click', () => {{
      activeFilter = btn.getAttribute('data-filter') || 'all';
      buttons.forEach((b) => b.classList.toggle('active', b === btn));
      apply();
    }});
  }});
  search.addEventListener('input', apply);
  toggleBtn.addEventListener('click', () => {{
    expanded = !expanded;
    cards.forEach((card) => {{ card.open = expanded; }});
    toggleBtn.textContent = expanded ? 'Collapse all' : 'Expand all';
  }});
}})();
</script>
</body>
</html>
"""


def render_suite_html(
    cassettes: Sequence[Cassette],
    *,
    warn_cassette_kb: int = 256,
    pricing_overrides: Mapping[str, ModelPricing] | None = None,
) -> str:
    """Render an overview HTML report covering an entire suite of cassettes."""

    suite = analyze_suite(
        cassettes,
        warn_cassette_kb=warn_cassette_kb,
        pricing_overrides=pricing_overrides,
    )

    case_rows = "\n".join(
        f"""<tr>
          <td><strong>{html.escape(c.case)}</strong></td>
          <td>{c.steps_total} ({c.llm_steps}/{c.tool_steps})</td>
          <td>{c.total_input_tokens}→{c.total_output_tokens}</td>
          <td>${c.effective_cost_usd:.4f}</td>
          <td>{c.total_duration_ms:.0f} ms</td>
          <td>{_format_kb(c.payload_bytes)}</td>
          <td>{f"{c.context_growth_factor:.1f}x" if c.context_growth_factor else "—"}</td>
          <td>{c.warning_count}</td>
        </tr>"""
        for c in suite.cases
    )

    tool_rows = "\n".join(
        f"""<tr>
          <td><code>{html.escape(t.name)}</code></td>
          <td>{t.calls}</td>
          <td>{t.total_duration_ms:.0f} ms</td>
          <td>{t.avg_duration_ms:.1f} ms</td>
          <td>{_format_kb(t.total_response_bytes)}</td>
        </tr>"""
        for t in suite.tools
    )

    warning_items = [
        f"<li><strong>{html.escape(c.case)}</strong>: {html.escape(f.title)} — "
        f'<span class="finding-detail">{html.escape(f.detail)}</span></li>'
        for c in suite.cases
        for f in c.findings
        if f.severity == "warning"
    ]
    warnings_html = (
        f'<ul class="findings">{"".join(warning_items)}</ul>'
        if warning_items
        else '<p class="ok-msg">No warnings across the suite.</p>'
    )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Runlog Suite Report</title>
<style>{_COMMON_CSS}</style>
</head>
<body>
<main>
  <h1>Runlog suite report</h1>
  <div class="sub">
    {suite.cases_count} cases · models: {html.escape(", ".join(suite.models_used) or "none")}
  </div>
  <section class="stats">
    <div class="stat"><b>{suite.cases_count}</b><span>cases</span></div>
    <div class="stat">
      <b>{suite.total_steps}</b>
      <span>steps ({suite.total_llm_steps} llm / {suite.total_tool_steps} tool)</span>
    </div>
    <div class="stat">
      <b>{suite.total_input_tokens}→{suite.total_output_tokens}</b>
      <span>tokens</span>
    </div>
    <div class="stat"><b>${suite.total_cost_usd:.4f}</b><span>total cost</span></div>
    <div class="stat"><b>{suite.total_duration_ms:.0f} ms</b><span>recorded time</span></div>
    <div class="stat"><b>{suite.total_warnings}</b><span>warnings</span></div>
  </section>
  <section class="panel">
    <h3>Cases</h3>
    <table>
      <thead>
        <tr>
          <th>Case</th><th>Steps (L/T)</th><th>Tokens</th><th>Cost</th>
          <th>Duration</th><th>Size</th><th>Ctx Growth</th><th>Warnings</th>
        </tr>
      </thead>
      <tbody>{case_rows or '<tr><td colspan="8">No cassettes found.</td></tr>'}</tbody>
    </table>
  </section>
  <section class="panel">
    <h3>Tool footprint</h3>
    <table>
      <thead>
        <tr><th>Tool</th><th>Calls</th><th>Total ms</th><th>Avg ms</th><th>Total output</th></tr>
      </thead>
      <tbody>{tool_rows or '<tr><td colspan="5">No tool calls recorded.</td></tr>'}</tbody>
    </table>
  </section>
  <section class="panel">
    <h3>Suite warnings ({suite.total_warnings})</h3>
    {warnings_html}
  </section>
</main>
</body>
</html>
"""
