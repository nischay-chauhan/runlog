# Cassette format v1

A cassette is the recorded transcript of one agent case. It is plain JSON so it
can be reviewed, diffed, and committed next to tests.

## Location

By default:

```text
.runlog/cassettes/<case>.json
```

Configure with `[tool.runlog].cassette-dir` or `--runlog-dir`.

Case names must match `[A-Za-z0-9][A-Za-z0-9._-]{0,127}` and may not contain
`..`. This prevents path traversal.

## Example

```json
{
  "schema_version": 1,
  "case": "refund_question",
  "created_at": "2026-11-29T17:31:36.196988Z",
  "git_sha": null,
  "input": null,
  "output": {
    "answer": "You refunded $980.50 in November 2026."
  },
  "steps": [
    {
      "index": 0,
      "type": "llm",
      "name": "planner",
      "request_hash": "sha256:6c9947...",
      "request": {
        "question": "How much did we refund in November 2026?",
        "schema": "reimbursements(month TEXT, amount REAL)"
      },
      "response": {
        "sql": "SELECT SUM(amount) AS total FROM reimbursements WHERE month = '2026-11'"
      },
      "usage": {
        "input_tokens": 0,
        "output_tokens": 0,
        "cost_usd": 0.0
      },
      "duration_ms": 0.000636,
      "error": null
    }
  ],
  "metrics": {
    "duration_ms": 0.276706,
    "cost_usd": 0.0
  },
  "metadata": {}
}
```

## Fields

| Field | Type | Description |
|---|---|---|
| `schema_version` | integer | Format version. Currently `1`. |
| `case` | string | Safe case name; also the file name. |
| `created_at` | ISO 8601 datetime | When the cassette was written. |
| `git_sha` | string or null | Optional source revision. |
| `input` | any | Optional case input, for humans. |
| `output` | any | Final result captured by `assert_snapshot`. |
| `steps` | array | Ordered LLM and tool calls. |
| `metrics.duration_ms` | number | Wall-clock case duration. |
| `metrics.cost_usd` | number | Sum of step costs. |
| `metadata` | object | Free-form extension space. |

### Step

| Field | Type | Description |
|---|---|---|
| `index` | integer | Zero-based, contiguous position. |
| `type` | `"llm"` or `"tool"` | Call kind. |
| `name` | string | Stable logical name (e.g. `planner`, `run_sql`). |
| `request_hash` | string | `sha256:` + SHA-256 of canonical JSON. |
| `request` | any | Redacted request payload. |
| `response` | any | JSON-safe response. |
| `usage` | object | Token counts and cost. |
| `duration_ms` | number | Real call duration during recording. |
| `error` | string or null | Reserved for recorded failures. |

## Request fingerprinting

`request_hash` is computed from canonical JSON:

- object keys sorted;
- separators `,` and `:` without spaces;
- UTF-8 encoded;
- non-JSON values converted by `jsonable()`.

This makes the fingerprint independent of dictionary insertion order.

Replay compares the recorded `request_hash` with the hash of the request the
agent produced. If they differ, replay fails with the step index and a pointer
to `--runlog-update`.

## Matching algorithm

Replay is positional, not search-based:

```text
cursor = 0
for each call:
    step = steps[cursor]
    require step.type == call.type
    require step.name == call.name
    require step.request_hash == hash(call.request)
    return step.response
    cursor += 1
on close:
    require cursor == len(steps)   # strict mode
```

Positional matching is deliberate: it catches a changed execution order, which
a name-based lookup would hide.

## Redaction

Before hashing and writing:

- keys named `api_key`, `apikey`, `authorization`, `password`, `secret`,
  `token`, `access_token`, or `refresh_token` become `"[REDACTED]"`;
- every string is scanned with the regexes in `[tool.runlog].redact` and matches
  become `"[REDACTED]"`.

Redaction happens before the request hash, so replay must use the same redaction
configuration. Keep `redact` in `pyproject.toml` so it applies everywhere.

## Compatibility rules

- Adding optional fields is backward compatible.
- Removing or renaming fields requires a new `schema_version`.
- A reader must reject an unknown `schema_version` rather than guess.
- Cassettes are expected to be committed; keep them small and deterministic.

## Why JSON instead of a database

- Reviewable in a pull request.
- Diffable with standard tools.
- Portable across machines and CI.
- No service to run.
- Easy to redact and archive.

The trade-off is file size and no indexed queries. If that becomes a problem,
the format can gain an optional compressed/blob mode without changing the
in-memory model.
