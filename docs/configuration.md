# Configuration

Runlog reads configuration from the nearest `pyproject.toml`, environment
variables, and explicit pytest/CLI arguments.

## Precedence

Highest to lowest:

1. explicit arguments (`pytest --runlog-*`, `runlog --dir`);
2. environment variables (`RUNLOG_MODE`, `RUNLOG_CASSETTE_DIR`);
3. `[tool.runlog]` in the nearest `pyproject.toml`;
4. built-in defaults.

The nearest `pyproject.toml` is found by walking up from the project root
(pytest's `rootpath`, or the current directory for the CLI). That directory is
the **project root**; relative cassette directories resolve against it.

## Full example

```toml
[tool.runlog]
mode = "replay"
cassette-dir = ".runlog/cassettes"
strict = true
redact = ["sk-[A-Za-z0-9]+", "Bearer [A-Za-z0-9._-]+"]
warn-cassette-kb = 256
max-cassette-kb = 1024
history-limit = 20

[tool.runlog.pricing."my-custom-model"]
input = 0.50
output = 2.00
```

## Settings

### `mode`

```toml
mode = "replay"
```

One of `off`, `record`, `replay`, or `update`. Default `off`.

| Mode | Behavior |
|---|---|
| `off` | `runlog.case()` raises a `RunlogError` |
| `record` | Execute real calls and write a new cassette |
| `replay` | Load the cassette and never execute real calls |
| `update` | Execute real calls and replace the cassette |

Pytest flags override this setting:

```bash
pytest --runlog-record
pytest --runlog-replay
pytest --runlog-update
```

The flags are mutually exclusive. Environment variable: `RUNLOG_MODE`.

Keep `mode = "replay"` in committed configuration so CI is deterministic, and
select recording explicitly on the command line.

### `cassette-dir`

```toml
cassette-dir = ".runlog/cassettes"
```

Directory containing `<case>.json` files. Default `.runlog/cassettes`.

Relative paths resolve against the project root, not the current directory.
Environment variable: `RUNLOG_CASSETTE_DIR`.

Overrides:

```bash
pytest --runlog-dir path/to/cassettes
runlog list --dir path/to/cassettes
```

### `strict`

```toml
strict = true
```

Default `true`. On replay, fail when the agent makes fewer calls than the
cassette recorded. More calls than recorded always fail at the extra call.

Disable for intentional shorter paths:

```bash
pytest --runlog-replay --runlog-no-strict
```

or:

```toml
strict = false
```

Prefer fixing the agent or re-recording over disabling strict mode.

### `redact`

```toml
redact = ["sk-[A-Za-z0-9]+", "Bearer [A-Za-z0-9._-]+"]
```

A list of Python regular expressions applied to every recorded string before
hashing and writing. Matches become `"[REDACTED]"`.

Runlog also redacts these keys automatically (case-insensitive exact match):

- `access_token`
- `api_key`
- `apikey`
- `authorization`
- `password`
- `refresh_token`
- `secret`
- `token`

Redaction is part of request canonicalization: the same configuration must be
used when recording and replaying. Keep `redact` in `pyproject.toml` so every
environment agrees.

Invalid regexes raise `ConfigError`.

Redaction is best-effort. Review cassettes before committing them.

### `warn-cassette-kb`

```toml
warn-cassette-kb = 256
```

Positive integer. Adds an `oversized_cassette` warning to insights and reports
when a cassette's JSON payload reaches this size. Default `256`.

### `max-cassette-kb`

```toml
max-cassette-kb = 1024
```

Optional positive integer. A hard cap at save time. When exceeded, Runlog raises
`CassetteError` and names the largest step. Unset by default.

Use this to keep committed fixtures reviewable. For very large tool outputs,
store a reference outside the cassette instead of raising the limit.

### `history-limit`

```toml
history-limit = 20
```

Non-negative integer. Number of archived runs kept per case. Default `20`; `0`
disables history.

Archives live under `<cassette-dir>/.history/<case>/` and are written in record
and update modes.

### `pricing`

```toml
[tool.runlog.pricing."my-custom-model"]
input = 0.50
output = 2.00
```

USD per 1M input and output tokens. Values must be non-negative numbers.
Overrides extend the built-in registry and are applied by exact match,
provider-prefix-stripped match, then longest-prefix match.

See [Pricing](capabilities.md#14-pricing) for the default table and resolution
order.

## Environment variables

| Variable | Overrides |
|---|---|
| `RUNLOG_MODE` | `[tool.runlog].mode`, unless a pytest flag is present |
| `RUNLOG_CASSETTE_DIR` | `[tool.runlog].cassette-dir`, unless `--runlog-dir`/`--dir` is present |

Example:

```bash
RUNLOG_MODE=replay RUNLOG_CASSETTE_DIR=fixtures/cassettes pytest
```

Invalid mode values raise `ConfigError`.

## Pytest options

| Option | Effect |
|---|---|
| `--runlog-record` | Set mode to `record` |
| `--runlog-replay` | Set mode to `replay` |
| `--runlog-update` | Set mode to `update` |
| `--runlog-dir PATH` | Override cassette directory |
| `--runlog-no-strict` | Set `strict = false` |

Only one mode flag may be used. Multiple flags produce a pytest usage error.

The plugin also registers the `runlog` marker:

```python
@pytest.mark.runlog
def test_agent(runlog): ...
```

## Initialization

```bash
runlog init
runlog init --dir fixtures/cassettes
runlog init --with-action
```

`runlog init` writes the defaults shown above, creates the cassette directory,
and optionally writes a GitHub Actions workflow. A custom `--dir` is reflected
in the generated `cassette-dir`.

See [CLI: init](cli.md#runlog-init) for details.

## Validation

Runlog validates configuration eagerly and reports the setting name:

```text
runlog: error: [tool.runlog].strict must be a boolean
runlog: error: [tool.runlog].redact contains invalid regex '[': unterminated character set
runlog: error: [tool.runlog].warn-cassette-kb must be a positive integer, got 0
```

Pytest converts configuration errors into usage errors, so they fail before any
test runs.
