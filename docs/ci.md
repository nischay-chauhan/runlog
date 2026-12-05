# CI and GitHub Action

The point of Runlog is to replay committed cassettes in CI with no API keys and
no network. This page shows the minimal workflow, the generated workflow, the
composite Action, PR summaries, and report artifacts.

## Minimal pytest workflow

Install Runlog and the SDK extras your tests assert on, then run replay:

```yaml
name: Agent regression

on:
  pull_request:

permissions:
  contents: read

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v6
        with:
          enable-cache: true
      - run: uv sync --frozen --extra openai
      - run: uv run pytest --runlog-replay
```

Swap `openai` for the extras your agent uses:

```bash
uv sync --frozen --extra anthropic
uv sync --frozen --extra gemini
uv sync --frozen --extra langchain
uv sync --frozen --extra openai-agents
uv sync --frozen --extra litellm
uv sync --frozen --extra http
uv sync --frozen --extra watch
```

Extras can be combined. The import name is always `runlog`.

Replay does not call real SDK methods, so no provider key is needed. If your
tests assert on SDK response types, install the matching extra in CI; otherwise
replay returns the recorded JSON dictionary.

## Generated workflow

```bash
uv run runlog init --with-action
```

writes `.github/workflows/runlog.yml`:

```yaml
name: Runlog Agent Regression

on:
  pull_request:

permissions:
  contents: read
  pull-requests: write

jobs:
  runlog:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: astral-sh/setup-uv@v6
      - run: uv sync --frozen
      - uses: nischay-chauhan/runlog@main
```

The workflow uses `fetch-depth: 0` so `runlog pr-summary` can read the base
revision. The Action replays cassettes and posts or updates a PR summary
comment.

`--force` overwrites an existing generated workflow. `runlog init` does not
modify an existing `[tool.runlog]` section.

## Composite Action

```yaml
- uses: nischay-chauhan/runlog@main
  with:
    cassette-dir: .runlog/cassettes
    pytest-args: "--runlog-replay -q"
    fail-on-warnings: "true"
    comment-pr: "true"
```

### Inputs

| Input | Default | Behavior |
|---|---|---|
| `cassette-dir` | `.runlog/cassettes` | Cassette directory passed to pytest and `pr-summary` |
| `base-ref` | PR base SHA, else `HEAD~1` | Git ref used for the base cassette suite |
| `pytest-args` | `--runlog-replay` | Arguments passed to pytest; empty string skips pytest |
| `fail-on-warnings` | `"false"` | Pass `--fail-on-warnings` to `runlog pr-summary` |
| `comment-pr` | `"true"` | Post or update a PR comment on pull requests |
| `github-token` | `${{ github.token }}` | Token used for PR comments |

The Action runs `uv run pytest` and `uv run runlog` when `uv` and `uv.lock` are
present, and falls back to bare `pytest` and `runlog` otherwise. Make sure the
package is installed in the environment the Action uses.

### What it does

1. Optionally runs pytest replay with the configured arguments and cassette
   directory.
2. Runs `runlog pr-summary` against the base ref and writes the Markdown to
   `$RUNNER_TEMP/runlog-pr-summary.md`.
3. Appends the summary to the GitHub step summary.
4. On pull requests, creates or updates a comment containing the
   `<!-- runlog-pr-summary -->` marker.
5. Fails the step when `fail-on-warnings` is true, `--fail-on-warnings` is
   passed, and the head suite has behavioral warnings.

The PR summary includes suite metrics, added/removed/unchanged cases, per-case
diffs in collapsible sections, and behavioral warnings from the head suite.

### Permissions

```yaml
permissions:
  contents: read
  pull-requests: write
```

`contents: read` is enough for checkout and `git show`. `pull-requests: write`
is required only when `comment-pr` is true. If your repository uses a restricted
token, pass a token with comment permission via `github-token`.

### Base revisions

The Action picks the base ref in this order:

1. `base-ref` input, when non-empty;
2. the pull request base SHA (`github.event.pull_request.base.sha`);
3. `HEAD~1`.

`runlog pr-summary` reads the base cassettes from git with `git ls-tree` and
`git show`. Use `fetch-depth: 0` (or enough depth to include the base commit) or
pass a base directory with `--base-dir` in a custom step.

### Skipping pytest

Set `pytest-args: ""` to run only the PR summary. This is useful when another
job already runs pytest and you only want the comment:

```yaml
- uses: nischay-chauhan/runlog@main
  with:
    pytest-args: ""
```

### Failing on warnings

```yaml
- uses: nischay-chauhan/runlog@main
  with:
    fail-on-warnings: "true"
```

This fails the Action when the head suite contains any warning-severity finding
(duplicate calls, tool thrashing, context bloat, truncation, overhead, oversized
cassettes, recorded errors). It does not fail merely because a cassette was
added, removed, or changed.

## Reports as artifacts

Generate a suite report and upload it:

```yaml
- run: uv run runlog report --all --out runlog-suite-report.html
- uses: actions/upload-artifact@v4
  with:
    name: runlog-report
    path: runlog-suite-report.html
```

A single case report:

```bash
uv run runlog report refund_question --out reports/refund_question.html
```

Reports are self-contained HTML with no external assets, so the artifact opens
offline.

## PR summary without the Action

```yaml
- run: uv run runlog pr-summary --base-ref origin/main --out runlog-summary.md
- run: cat runlog-summary.md >> "$GITHUB_STEP_SUMMARY"
```

Use `--fail-on-warnings` if behavioral warnings should fail the job. Use
`--format json` if you want to process the summary in another step.

## Caching and frozen installs

`uv sync --frozen` uses the committed `uv.lock` and fails if the lock is stale.
Commit lockfile changes whenever dependencies or extras change.

With `astral-sh/setup-uv`, enable caching to speed up repeated runs:

```yaml
- uses: astral-sh/setup-uv@v6
  with:
    enable-cache: true
```

## What not to put in CI

- Provider API keys. Replay should not need them.
- Real network access. Replay should work offline.
- Cassettes with secrets. Redaction is best-effort; review before committing.
- `--runlog-record` or `--runlog-update` on pull requests. Record intentionally
  in a local branch and commit the reviewed cassette.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `Runlog is disabled` | No mode selected | Pass `--runlog-replay` or set `mode = "replay"` |
| `no cassette for case ...` | Cassette not committed or wrong `--runlog-dir` | Commit the cassette or fix the directory |
| `request changed at step N` | Agent behavior changed | Review the diff; re-record with `--runlog-update` if intentional |
| Replay returns a dict | SDK extra missing in CI | Install the extra or assert on JSON |
| PR summary has no base | Base ref not fetched | Use `fetch-depth: 0` or `--base-dir` |
| Action cannot find pytest/runlog | Package not installed in the environment | Add Runlog as a dev dependency and run `uv sync` first |
| Comment not posted | Missing permission or not a pull request event | Add `pull-requests: write`; run on `pull_request` |

See [Limitations](limitations.md) for the full boundary list.
