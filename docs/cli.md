# CLI reference

The `runlog` command inspects, analyzes, compares, and reports on recorded
cassettes. It does **not** run tests; use `pytest` with the Runlog flags for
record/replay.

```text
runlog [--version] [-h] COMMAND ...
```

Run `runlog COMMAND --help` for the parser's built-in help.

## Global behavior

- Configuration is loaded from the current working directory: the nearest
  `pyproject.toml` supplies `[tool.runlog]`.
- Relative cassette directories resolve against the project root (the directory
  containing that `pyproject.toml`), not the current directory.
- `--dir PATH` overrides the configured cassette directory for commands that
  accept it.
- Invalid configuration or cassette data is printed as
  `runlog: error: ...` on stderr and exits 1.
- Argparse usage errors exit 2.

Exit codes:

| Code | Meaning |
|---|---|
| `0` | Success |
| `1` | Runlog error, diff detected with `--exit-code`, judge not equivalent, or warnings with `--fail-on-warnings` |
| `2` | Invalid command-line usage |

## `runlog init`

Initialize a project.

```text
runlog init [--dir PATH] [--with-action] [--force]
```

| Option | Meaning |
|---|---|
| `--dir PATH` | Cassette directory to create. Defaults to `.runlog/cassettes` |
| `--with-action` | Write `.github/workflows/runlog.yml` |
| `--force` | Overwrite an existing generated workflow |

Behavior:

- Creates the cassette directory and a `.gitkeep` file if missing.
- Appends a default `[tool.runlog]` section to `pyproject.toml` if the section
  is missing.
- Creates a minimal `pyproject.toml` when none exists.
- With `--with-action`, writes a pull-request workflow using the composite
  Action. Refuses to overwrite unless `--force` is passed.
- If a custom `--dir` is used, the generated `cassette-dir` matches it.

Output:

```text
cassette dir: /path/to/project/.runlog/cassettes
updated pyproject.toml with [tool.runlog]
wrote .github/workflows/runlog.yml
```

The generated config is:

```toml
[tool.runlog]
mode = "replay"
cassette-dir = ".runlog/cassettes"
strict = true
warn-cassette-kb = 256
history-limit = 20
```

`init` is idempotent for `pyproject.toml`; it does not duplicate an existing
`[tool.runlog]` section.

## `runlog list`

List cassettes in the cassette directory.

```text
runlog list [--dir PATH] [--json]
```

| Option | Meaning |
|---|---|
| `--dir PATH` | Cassette directory |
| `--json` | Print suite insights JSON instead of the table |

Table columns include case name, step count, LLM/tool split, tokens, effective
cost (with `~` when estimated), duration, payload size, creation time, and a
warning count such as `!2w`.

The footer summarizes cases, steps, tokens, cost, duration, and warnings.

`--json` prints the full `SuiteInsights` document (the same shape as
`runlog insights --json`).

If the directory contains no valid cassettes:

```text
no cassettes in /path/to/cassettes
```

or `[]` with `--json`.

Invalid cassette files are skipped while listing.

## `runlog show`

Show one cassette as a timeline.

```text
runlog show CASE [--dir PATH] [--json]
```

| Argument/Option | Meaning |
|---|---|
| `CASE` | Case name (not a file path) |
| `--dir PATH` | Cassette directory |
| `--json` | Print the raw cassette JSON |

The text view includes:

- case name, creation time, git SHA, models;
- step count, duration split into LLM/tool/overhead, effective cost, size;
- context growth factor when there are multiple LLM turns;
- one line per step with index, type, name, token usage and context delta, cost,
  duration and percentage, payload size, model/duplicate/finish-reason tags;
- recorded errors;
- insights findings;
- the final output.

`--json` prints the cassette exactly as stored.

Missing cassette exits 1 with `no cassette for case ...`.

## `runlog insights`

Analyze one case or the whole suite.

```text
runlog insights [CASE] [--dir PATH] [--json]
```

| Argument/Option | Meaning |
|---|---|
| `CASE` | Optional case name; omit for the suite |
| `--dir PATH` | Cassette directory |
| `--json` | Print the insights JSON |

Case output includes steps, tokens, cost, duration, size, and findings. Suite
output includes aggregate metrics, models, per-tool footprint, and warnings.

Findings cover duplicate calls, tool thrashing, context bloat, repeated system
prompts, step errors, truncated output, latency bottlenecks, orchestration
overhead, oversized cassettes, missing snapshots, and redactions. See
[Insights](capabilities.md#7-insights) for the exact thresholds.

No cassettes prints:

```text
no cassettes in /path/to/cassettes
```

or `{"cases_count": 0, "cases": []}` with `--json`.

## `runlog diff`

Compare two cassettes.

```text
runlog diff LEFT RIGHT [--dir PATH] [--format {text,markdown,json}] [--exit-code]
```

| Argument/Option | Meaning |
|---|---|
| `LEFT` | Case name or path to a cassette JSON file |
| `RIGHT` | Case name or path to a cassette JSON file |
| `--dir PATH` | Cassette directory for names |
| `--format` | `text` (default), `markdown`, or `json` |
| `--exit-code` | Exit 1 when differences are detected |

`text` prints summary metrics, step changes, request/response unified diffs, and
the final-output diff. `markdown` emits GitHub-flavored Markdown suitable for a
PR comment. `json` emits the full `CassetteDiff` document.

`--exit-code` uses the diff's `has_changes` flag, which covers changed step
requests/responses and changed final output. Metric-only changes (tokens, cost,
duration) appear in the output but do not set the exit code by themselves.

Examples:

```bash
runlog diff refund_question refund_question_v2
runlog diff old.json new.json --format markdown
runlog diff before after --format json --exit-code
```

## `runlog history`

List archived runs or diff against one.

```text
runlog history CASE [--dir PATH] [--diff N] [--json]
```

| Argument/Option | Meaning |
|---|---|
| `CASE` | Case name |
| `--dir PATH` | Cassette directory |
| `--diff N` | Diff history index N against the current cassette |
| `--json` | Print history entries JSON when not diffing |

History entries are newest first; `0` is the newest archived run. Each entry
shows timestamp, steps, LLM/tool split, tokens, cost, and duration.

`--diff N` prints a text diff with labels `<case>@N` and `<case>@current`.
`--json` is ignored when `--diff` is used. An out-of-range index exits 1.

If no history exists:

```text
no history for case 'my_case'
```

History is archived automatically in record and update modes, under
`<cassette-dir>/.history/<case>/`. `history-limit` controls retention.

## `runlog judge`

Score semantic equivalence between the recorded output and a new output.

```text
runlog judge CASE --new-output TEXT [--dir PATH] [--model MODEL]
                  [--threshold FLOAT] [--api-key KEY] [--json]
```

| Argument/Option | Meaning |
|---|---|
| `CASE` | Case name |
| `--new-output TEXT` | Required new output string |
| `--dir PATH` | Cassette directory |
| `--model MODEL` | Judge model; default `gpt-4o-mini` |
| `--threshold FLOAT` | Equivalence threshold; default `0.8` |
| `--api-key KEY` | Override the OpenAI API key |
| `--json` | Print the full `JudgeResult` JSON |

Text output:

```text
score: 0.92  equivalent: yes  model: gpt-4o-mini  threshold: 0.8
reasoning: Both outputs state the same refund amount for November 2026.
```

Exit codes:

- `0` when the score is at or above the threshold;
- `1` when below the threshold, on a missing cassette, or when the judge call
  fails.

Requires the `openai` extra and network access. The judge compares JSON-safe
representations of both outputs. The Python API additionally supports a custom
`base_url`.

## `runlog watch`

Watch the cassette directory for changes.

```text
runlog watch [--dir PATH]
```

Prints a line per valid cassette change with timestamp, case, steps, tokens,
cost, duration, and warning status. It compares warning codes with the previous
analysis in memory and reports new, current, or resolved warnings.

Requires the `watch` extra:

```bash
uv sync --extra watch
```

No initial replay is performed; only file-change events are printed. Stop with
Ctrl+C.

## `runlog pr-summary`

Compare the current cassette suite with a base suite.

```text
runlog pr-summary [--dir PATH] [--base-ref REF] [--base-dir PATH]
                  [--format {markdown,json}] [--out PATH] [--fail-on-warnings]
```

| Option | Meaning |
|---|---|
| `--dir PATH` | Head cassette directory |
| `--base-ref REF` | Git ref for the base suite; default `HEAD~1` |
| `--base-dir PATH` | Base cassette directory; overrides `--base-ref` |
| `--format` | `markdown` (default) or `json` |
| `--out PATH` | Write output to a file instead of stdout |
| `--fail-on-warnings` | Exit 1 when the head suite has behavioral warnings |

The summary includes:

- suite metrics for base, head, and delta (cases, steps, tokens, cost,
  warnings);
- added, removed, and unchanged cases;
- changed cases with a full Markdown diff inside collapsible sections;
- behavioral warnings from the head suite.

The Markdown begins with `<!-- runlog-pr-summary -->`. The GitHub Action uses
that marker to update an existing PR comment.

`--base-ref` reads top-level cassette JSON files from git using `git ls-tree`
and `git show`. The ref must exist locally; in CI, fetch enough history
(`fetch-depth: 0`) or pass `--base-dir`. Invalid or nested files are skipped.

`--fail-on-warnings` does not fail on added, removed, or changed cassettes by
itself; it fails only when the head suite contains warning-severity findings.

## `runlog report`

Write a self-contained HTML report.

```text
runlog report [CASE | --all] [--dir PATH] [--out PATH]
```

| Argument/Option | Meaning |
|---|---|
| `CASE` | Render one case |
| `--all` | Render a suite overview |
| `--dir PATH` | Cassette directory |
| `--out PATH` | Output file |

Defaults:

- case: `<case>-report.html`
- suite: `runlog-suite-report.html`

Passing neither `CASE` nor `--all` exits 1 with
`specify a CASE name or pass --all`.

A case report includes headline metrics, a latency breakdown bar, a token
trajectory chart (when at least two LLM steps have usage), insights, the case
input, step filters and search, expandable request/response payloads, and the
final output.

A suite report includes totals, a per-case table, a tool footprint table, and
suite warnings. Reports are standalone HTML with no external assets.

## Configuration resolution

The CLI loads the nearest `pyproject.toml` from the current directory upward.
Relative cassette directories are resolved against that project root. Use
`--dir` to point at a different suite without editing config.

See [Configuration](configuration.md) for `[tool.runlog]`, environment
variables, pricing, redaction, and size limits.
