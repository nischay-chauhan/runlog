"""Self-contained HTML report rendering."""

from __future__ import annotations

import html
import json
from typing import Any

from runlog.cassette import Cassette, Step


def _pretty(value: Any) -> str:
    return html.escape(json.dumps(value, indent=2, ensure_ascii=False, default=str))


def _render_step(step: Step) -> str:
    tokens = ""
    if step.usage.input_tokens or step.usage.output_tokens:
        tokens = f"{step.usage.input_tokens}→{step.usage.output_tokens} tokens"
    cost = f"${step.usage.cost_usd:.4f}" if step.usage.cost_usd else ""
    meta = " · ".join(part for part in (f"{step.duration_ms:.0f} ms", tokens, cost) if part)
    return f"""
    <details>
      <summary>
        <span class="idx">#{step.index}</span>
        <span class="badge {step.type}">{step.type}</span>
        <span class="name">{html.escape(step.name)}</span>
        <span class="meta">{meta}</span>
      </summary>
      <div class="grid">
        <div><h4>Request</h4><pre>{_pretty(step.request)}</pre></div>
        <div><h4>Response</h4><pre>{_pretty(step.response)}</pre></div>
      </div>
    </details>"""


def render_html(cassette: Cassette) -> str:
    """Render a cassette as one portable HTML file."""

    steps = "\n".join(_render_step(step) for step in cassette.steps)
    output = _pretty(cassette.output)
    git_note = f" · git {html.escape(cassette.git_sha)}" if cassette.git_sha else ""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Runlog — {html.escape(cassette.case)}</title>
<style>
  :root {{
    color-scheme: light dark;
    --muted: #6b7280; --line: #d1d5db; --bg: #ffffff; --fg: #111827;
  }}
  @media (prefers-color-scheme: dark) {{
    :root {{ --muted: #9ca3af; --line: #374151; --bg: #0b0f19; --fg: #f3f4f6; }}
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 2rem; background: var(--bg); color: var(--fg);
    font: 15px/1.5 ui-sans-serif, system-ui, -apple-system, sans-serif;
  }}
  main {{ max-width: 1100px; margin: 0 auto; }}
  h1 {{ margin: 0 0 .25rem; font-size: 1.6rem; }}
  .sub {{ color: var(--muted); margin-bottom: 1.5rem; }}
  .stats {{
    display: flex; flex-wrap: wrap; gap: 1.5rem; padding: 1rem 1.25rem;
    border: 1px solid var(--line); border-radius: .75rem; margin-bottom: 1.5rem;
  }}
  .stat b {{ display: block; font-size: 1.1rem; }}
  .stat span {{
    color: var(--muted); font-size: .8rem;
    text-transform: uppercase; letter-spacing: .05em;
  }}
  details {{
    border: 1px solid var(--line); border-radius: .75rem;
    margin-bottom: .75rem; overflow: hidden;
  }}
  summary {{
    display: flex; align-items: center; gap: .6rem;
    padding: .8rem 1rem; cursor: pointer;
  }}
  summary:hover {{ background: color-mix(in srgb, var(--line) 25%, transparent); }}
  .idx {{ color: var(--muted); font-variant-numeric: tabular-nums; min-width: 2.5rem; }}
  .badge {{
    font-size: .7rem; text-transform: uppercase; letter-spacing: .06em;
    padding: .15rem .45rem; border-radius: .35rem; border: 1px solid var(--line);
  }}
  .badge.llm {{ color: #7c3aed; }} .badge.tool {{ color: #0d9488; }}
  .name {{ font-weight: 600; }}
  .meta {{ margin-left: auto; color: var(--muted); font-size: .85rem; }}
  .grid {{
    display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: 1rem; padding: 0 1rem 1rem;
  }}
  .grid > div {{ min-width: 0; }}
  @media (max-width: 760px) {{ .grid {{ grid-template-columns: 1fr; }} }}
  h4 {{
    margin: .5rem 0 .35rem; font-size: .8rem;
    text-transform: uppercase; color: var(--muted);
  }}
  pre {{
    margin: 0; padding: .8rem; overflow: auto; border: 1px solid var(--line);
    border-radius: .5rem; font-size: .82rem; max-height: 24rem;
    white-space: pre-wrap; overflow-wrap: anywhere;
  }}
  .output {{ margin-top: 1.5rem; }}
</style>
</head>
<body>
<main>
  <h1>{html.escape(cassette.case)}</h1>
  <div class="sub">Recorded {cassette.created_at.isoformat()}{git_note}</div>
  <section class="stats">
    <div class="stat"><b>{len(cassette.steps)}</b><span>steps</span></div>
    <div class="stat"><b>{cassette.metrics.duration_ms:.0f} ms</b><span>duration</span></div>
    <div class="stat"><b>${cassette.metrics.cost_usd:.4f}</b><span>cost</span></div>
  </section>
  {steps}
  <section class="output">
    <h4>Final output</h4>
    <pre>{output}</pre>
  </section>
</main>
</body>
</html>
"""
