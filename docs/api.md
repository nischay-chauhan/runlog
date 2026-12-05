# Python API reference

This page documents the public Python surface. Most users only need the pytest
fixture, `Case`, and `instrument()`. The rest is available for custom tooling,
CI scripts, and adapters.

The top-level `runlog` package exports the stable convenience API:

```python
from runlog import (
    Case,
    CaseInsights,
    Cassette,
    CassetteDiff,
    HistoryEntry,
    HistoryStore,
    InsightFinding,
    JudgeResult,
    Metrics,
    ModelPricing,
    PRSummary,
    RunlogSession,
    Step,
    StepDiff,
    StepInsight,
    SuiteInsights,
    Usage,
    analyze_cassette,
    analyze_suite,
    build_pr_summary,
    diff_cassettes,
    format_pr_summary_markdown,
    instrument,
    instrument_agent,
    instrument_agents_runner,
    instrument_anthropic,
    instrument_chat_model,
    instrument_gemini,
    instrument_httpx,
    instrument_litellm,
    instrument_openai,
    instrument_requests,
    instrument_tool,
    judge_outputs,
    watch,
)
```

Modules such as `runlog.config`, `runlog.storage`, `runlog.report`, and
`runlog.pricing` are documented here for advanced use but are not re-exported at
the top level.

!!! note "Alpha stability"
    Runlog is pre-1.0. The documented API is the intended public surface, but
    signatures may change in a minor release. The cassette `schema_version = 1`
    format is the compatibility boundary.

## Core recording

### `RunlogSession`

```python
class RunlogSession:
    def __init__(
        self,
        store: CassetteStore,
        mode: Mode = "off",
        *,
        strict: bool = True,
        redact: Sequence[str] = (),
        pricing: Mapping[str, ModelPricing] | None = None,
        max_cassette_kb: int | None = None,
        warn_cassette_kb: int = 256,
        history_limit: int = 20,
        capture_git_sha: bool = True,
    ) -> None: ...

    @contextmanager
    def case(self, name: str, *, input: Any = None) -> Iterator[Case]: ...

    def assert_snapshot(self, actual: Any) -> None: ...

    def assert_semantic_snapshot(
        self,
        actual: Any,
        *,
        model: str = "gpt-4o-mini",
        threshold: float = 0.8,
        api_key: str | None = None,
        base_url: str | None = None,
    ) -> JudgeResult | None: ...
```

State shared by all cases in a test session. The pytest fixture constructs one
from resolved configuration.

- `mode`: `"off"`, `"record"`, `"replay"`, or `"update"`. `case()` raises
  `RunlogError` when off.
- `strict`: enforce that replay uses every recorded step.
- `redact`: regex strings applied to recorded strings.
- `pricing`: custom model prices.
- `max_cassette_kb` / `warn_cassette_kb`: size guard settings.
- `history_limit`: archives kept per case; `0` disables.
- `capture_git_sha`: best-effort short git SHA stored in new cassettes.
- `records`: list of `CaseRunRecord` telemetry collected by the pytest plugin.

`case(name, input=...)` is a context manager. In record/update mode it creates a
new cassette and optionally stores the input. In replay mode it loads the named
cassette. Errors inside the block are re-raised; a failed recording is not
saved.

`assert_snapshot()` and `assert_semantic_snapshot()` delegate to the most recent
case. They must be called after a `case(...)` block.

Example without pytest:

```python
from runlog import RunlogSession
from runlog.storage import CassetteStore

session = RunlogSession(CassetteStore(".runlog/cassettes"), mode="replay")
with session.case("refund_question") as case:
    result = agent(question, case)
session.assert_snapshot(result)
```

### `Case`

```python
class Case:
    cassette: Cassette
    mode: Mode
    store: CassetteStore
    strict: bool

    @property
    def name(self) -> str: ...

    def set_input(self, value: Any) -> None: ...
    def insights(self) -> CaseInsights: ...

    def llm(
        self,
        *,
        name: str,
        request: Any,
        call: Callable[[], T],
        usage: Usage | Callable[[T], Usage] | None = None,
        serialize: Callable[[T], Any] | None = None,
        deserialize: Callable[[Any], T] | None = None,
        capture_errors: bool = False,
    ) -> T: ...

    async def llm_async(
        self,
        *,
        name: str,
        request: Any,
        call: Callable[[], Awaitable[T]],
        usage: Usage | Callable[[T], Usage] | None = None,
        serialize: Callable[[T], Any] | None = None,
        deserialize: Callable[[Any], T] | None = None,
        capture_errors: bool = False,
    ) -> T: ...

    def tool(
        self,
        *,
        name: str,
        args: Any,
        call: Callable[[], T],
        serialize: Callable[[T], Any] | None = None,
        deserialize: Callable[[Any], T] | None = None,
        capture_errors: bool = False,
    ) -> T: ...

    async def tool_async(
        self,
        *,
        name: str,
        args: Any,
        call: Callable[[], Awaitable[T]],
        serialize: Callable[[T], Any] | None = None,
        deserialize: Callable[[Any], T] | None = None,
        capture_errors: bool = False,
    ) -> T: ...

    def assert_snapshot(self, actual: Any) -> None: ...

    def assert_semantic_snapshot(
        self,
        actual: Any,
        *,
        model: str = "gpt-4o-mini",
        threshold: float = 0.8,
        api_key: str | None = None,
        base_url: str | None = None,
    ) -> JudgeResult | None: ...

    def close(self) -> None: ...
```

One recorded or replayed agent case. Created by `RunlogSession.case()`.

`llm()` and `tool()` are the core primitives:

| Parameter | Meaning |
|---|---|
| `name` | Stable step name used for replay matching |
| `request` / `args` | JSON-safe input; redacted and fingerprinted |
| `call` | Real callable; executed only in record/update mode |
| `usage` | Fixed `Usage` or `Callable[[T], Usage]` for LLM token counts |
| `serialize` | Convert a live result to JSON-safe data before storage |
| `deserialize` | Rebuild the caller's expected object during replay |
| `capture_errors` | Record an error step and re-raise instead of skipping the step |

`llm_async()` and `tool_async()` behave the same with awaitable callables.

`set_input()` records the case input in record/update mode. It is a no-op in
replay mode.

`insights()` returns `CaseInsights` for the in-memory cassette.

`close()` is normally called by the context manager. In record/update mode it
recomputes metrics, saves the cassette, and archives history. In replay mode it
enforces strict mode. Calling it twice is safe.

### `Usage`

```python
class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
```

Frozen Pydantic model; all fields must be non-negative and unknown fields are
rejected.

```python
from runlog import Usage

usage = Usage(input_tokens=120, output_tokens=48, cost_usd=0.00042)
```

If `cost_usd` is zero and tokens are present, LLM recording fills it from the
pricing registry.

### `Step`

```python
class Step(BaseModel):
    index: int
    type: Literal["llm", "tool"]
    name: str
    request_hash: str
    request: Any = None
    response: Any = None
    usage: Usage = Usage()
    duration_ms: float = 0.0
    error: str | None = None
```

One recorded LLM or tool call. `index` is zero-based and contiguous.

### `Metrics`

```python
class Metrics(BaseModel):
    duration_ms: float = 0.0
    cost_usd: float = 0.0
```

Aggregate metrics for a cassette.

### `Cassette`

```python
class Cassette(BaseModel):
    schema_version: int = 1
    case: str
    created_at: datetime
    git_sha: str | None = None
    input: Any = None
    output: Any = None
    steps: list[Step] = []
    metrics: Metrics = Metrics()
    metadata: dict[str, Any] = {}

    def add_step(self, step: Step) -> Step: ...
    def recompute_metrics(self, *, duration_ms: float | None = None) -> None: ...
    def to_json(self) -> str: ...
    @classmethod
    def from_json(cls, data: str) -> Cassette: ...
```

The recorded transcript for one case. `case` must satisfy
`[A-Za-z0-9][A-Za-z0-9._-]{0,127}` and may not contain `..`. Unknown fields and
unknown `schema_version` values are rejected.

- `add_step()` enforces contiguous indexes.
- `recompute_metrics()` sums step cost and uses the provided wall-clock
  duration, or the sum of step durations when omitted.
- `to_json()` returns pretty-printed JSON.
- `from_json()` wraps validation failures in `CassetteError`.

```python
from runlog import Cassette

cassette = Cassette.from_json(open("cassette.json").read())
print(cassette.case, len(cassette.steps), cassette.metrics.cost_usd)
```

## Configuration

### `load_config`

```python
def load_config(
    start: Path | str | None = None,
    *,
    mode: Mode | None = None,
    cassette_dir: Path | str | None = None,
    strict: bool | None = None,
) -> Config: ...
```

Resolve configuration starting from `start` (defaults to the current directory).
It finds the nearest `pyproject.toml`, then applies environment variables and
explicit arguments. Relative cassette directories resolve against the project
root.

Raises `ConfigError` for invalid values.

```python
from runlog.config import load_config

config = load_config(mode="replay")
print(config.cassette_dir, config.strict)
```

### `Config`

```python
@dataclass(frozen=True, slots=True)
class Config:
    cassette_dir: Path = Path(".runlog") / "cassettes"
    mode: Mode = "off"
    strict: bool = True
    redact: tuple[str, ...] = ()
    project_root: Path = Path()
    warn_cassette_kb: int = 256
    max_cassette_kb: int | None = None
    pricing: tuple[tuple[str, ModelPricing], ...] = ()
    history_limit: int = 20

    def pricing_map(self) -> dict[str, ModelPricing]: ...
```

Resolved configuration. `pricing_map()` returns the custom overrides as a
dictionary.

### `Mode`

```python
Mode = Literal["off", "record", "replay", "update"]
MODES: tuple[Mode, ...] = ("off", "record", "replay", "update")
```

## Storage

### `CassetteStore`

```python
class CassetteStore:
    root: Path

    def __init__(self, root: Path | str) -> None: ...
    def path_for(self, case: str) -> Path: ...
    def exists(self, case: str) -> bool: ...
    def save(self, cassette: Cassette) -> Path: ...
    def load(self, case: str) -> Cassette: ...
    def list(self) -> list[CassetteSummary]: ...
    def history_store(self) -> HistoryStore: ...
```

Filesystem storage for cassettes.

- `save()` writes atomically via a temporary file and `replace()`.
- `load()` raises `CassetteNotFound` when missing and `CassetteError` for
  malformed data.
- `list()` returns valid cassettes newest first and silently skips invalid
  files.
- `path_for()` rejects unsafe case names.

```python
from runlog.storage import CassetteStore

store = CassetteStore(".runlog/cassettes")
for summary in store.list():
    print(summary.case, summary.steps, summary.cost_usd)
```

### `CassetteSummary`

```python
@dataclass(frozen=True, slots=True)
class CassetteSummary:
    case: str
    path: Path
    created_at: datetime
    steps: int
    cost_usd: float
```

Lightweight metadata returned by `CassetteStore.list()`.

### `HistoryStore`

```python
class HistoryStore:
    root: Path

    def __init__(self, root: Path) -> None: ...
    def record(self, cassette: Cassette, *, limit: int = 20) -> Path | None: ...
    def list(self, case: str) -> list[HistoryEntry]: ...
    def load(self, case: str, index: int) -> Cassette: ...
```

Archives cassettes under `<root>/.history/<case>/<timestamp>.json`.

- `record()` writes a copy and prunes old entries; returns `None` when
  `limit == 0`.
- `list()` returns entries newest first and skips invalid files.
- `load()` uses zero-based index (`0` = newest) and raises `CassetteNotFound`
  when out of range.

### `HistoryEntry`

```python
@dataclass(frozen=True, slots=True)
class HistoryEntry:
    case: str
    timestamp: datetime
    path: Path
    steps: int
    llm_steps: int
    tool_steps: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    duration_ms: float

    def to_dict(self) -> dict[str, Any]: ...
```

Summary of one archived run.

## Instrumentation

### `instrument`

```python
def instrument(target: Any, case: Case, *, name: str | None = None) -> Any: ...
```

Auto-detect the target shape and return a recording proxy. Detection order:

1. Anthropic (`messages.create`)
2. OpenAI (`chat.completions` or `responses`)
3. Gemini (`models.generate_content`)
4. LiteLLM (`completion` and `acompletion`)
5. LangChain (`invoke` and `ainvoke`)
6. OpenAI Agents `Runner` (`run` and `run_sync`)
7. OpenAI Agents `Agent` (`tools` plus `model` or `handoffs`)
8. HTTP (`request` callable; `httpx` detected by module name)
9. Callable (`instrument_tool`)

Raises `RunlogError` if nothing matches.

```python
from openai import OpenAI
from runlog import instrument

with runlog.case("answer") as case:
    client = instrument(OpenAI(), case)
    response = client.chat.completions.create(...)
```

### `instrument_openai`

```python
def instrument_openai(
    client: Any, case: Case, *, name_prefix: str = "openai"
) -> InstrumentedOpenAI: ...
```

Wrap an `OpenAI` or `AsyncOpenAI` client. Records:

- `client.chat.completions.create`
- `client.responses.create`

Step names are `<name_prefix>.chat.completions` and `<name_prefix>.responses`.
Other attributes are delegated.

Replay rebuilds `openai.types.chat.ChatCompletion` or
`openai.types.responses.Response` when the SDK is installed, and returns the
recorded dict otherwise.

### `instrument_anthropic`

```python
def instrument_anthropic(
    client: Any, case: Case, *, name_prefix: str = "anthropic"
) -> InstrumentedAnthropic: ...
```

Wrap an `Anthropic` or `AsyncAnthropic` client. Records
`client.messages.create` as `<name_prefix>.messages`.

Replay rebuilds `anthropic.types.Message` when installed.

### `instrument_gemini`

```python
def instrument_gemini(
    client: Any, case: Case, *, name_prefix: str = "gemini"
) -> InstrumentedGemini: ...
```

Wrap a `google.genai.Client`. Records `client.models.generate_content` and
`client.aio.models.generate_content` as
`<name_prefix>.models.generate_content`.

Replay rebuilds `google.genai.types.GenerateContentResponse` when installed.

### `instrument_chat_model`

```python
def instrument_chat_model(
    model: Any, case: Case, *, name: str = "langchain.chat"
) -> InstrumentedChatModel: ...
```

Wrap a LangChain chat model. Records `invoke` and `ainvoke` under `name`.
Callback handlers are removed from the recorded request. Other methods are
delegated.

Wrap **after** `bind_tools()` or `with_structured_output()`.

Replay rebuilds `langchain_core.messages.AIMessage` when installed.

### `instrument_agents_runner`

```python
def instrument_agents_runner(
    runner: Any, case: Case, *, name_prefix: str = "openai_agents"
) -> InstrumentedRunner: ...
```

Wrap the OpenAI Agents `Runner`. `run()` and `run_sync()` instrument the starting
agent before execution and store the run input when the cassette has none.

Recorded steps:

- `<name_prefix>.model` for model responses;
- `<name_prefix>.tool.<tool_name>` for tool invocations.

### `instrument_agent`

```python
def instrument_agent(
    agent: Any,
    case: Case,
    *,
    name_prefix: str = "openai_agents",
    _seen: set[int] | None = None,
) -> Any: ...
```

Instrument an `agents.Agent` in place: wraps its model, its tools, and
recursively its handoff targets. Idempotent for already-wrapped tools. The
`_seen` parameter is an internal recursion guard.

### `instrument_litellm`

```python
def instrument_litellm(
    target: Any, case: Case, *, name: str = "litellm.completion"
) -> InstrumentedLiteLLM: ...
```

Wrap the `litellm` module or a compatible client. Records `completion` and
`acompletion` under `name`.

LiteLLM's `_hidden_params.response_cost` is preserved when present. Replay
rebuilds `litellm.types.utils.ModelResponse` when installed.

### `instrument_httpx`

```python
def instrument_httpx(
    client: Any, case: Case, *, name_prefix: str = "http"
) -> InstrumentedHttpx: ...
```

Wrap an `httpx.Client` or `httpx.AsyncClient`. Records `request()` and the
`get`, `post`, `put`, `patch`, `delete`, `head`, and `options` helpers as tool
steps named `<name_prefix>.GET`, `<name_prefix>.POST`, and so on.

### `instrument_requests`

```python
def instrument_requests(
    client: Any, case: Case, *, name_prefix: str = "http"
) -> InstrumentedRequests: ...
```

Wrap the `requests` module or a `requests.Session`. Same recording shape as
`instrument_httpx`.

### `ReplayedHTTPResponse`

```python
class ReplayedHTTPResponse:
    status_code: int
    headers: dict[str, str]
    text: str
    content: bytes
    url: str

    def json(self) -> Any: ...
    def raise_for_status(self) -> None: ...
```

Lightweight response returned during HTTP replay. It implements the common read
surface, not the full `requests.Response` or `httpx.Response` API. HTTP
streaming is not recorded.

### `instrument_tool`

```python
def instrument_tool(
    case: Case,
    *,
    name: str | None = None,
    serialize: Callable[[Any], Any] | None = None,
    deserialize: Callable[[Any], Any] | None = None,
) -> Callable[[F], F]: ...
```

Return a decorator that records a Python function as a tool step. The default
name is `fn.__name__`.

```python
from runlog import instrument_tool

with runlog.case("lookup") as case:
    lookup = instrument_tool(case, name="lookup_customer")(lookup_customer)
    customer = lookup("cust_42")
```

Arguments are bound with `inspect.signature`; if binding fails, positional and
keyword arguments are stored separately. Sync and async functions are both
supported. `serialize`/`deserialize` handle non-JSON results.

## Insights

### `analyze_cassette`

```python
def analyze_cassette(
    cassette: Cassette,
    *,
    warn_cassette_kb: int = 256,
    pricing_overrides: Mapping[str, ModelPricing] | None = None,
) -> CaseInsights: ...
```

Compute metrics, per-step telemetry, and findings for one cassette.

### `analyze_suite`

```python
def analyze_suite(
    cassettes: Sequence[Cassette],
    *,
    warn_cassette_kb: int = 256,
    pricing_overrides: Mapping[str, ModelPricing] | None = None,
) -> SuiteInsights: ...
```

Aggregate case insights and per-tool statistics across a suite.

### `CaseInsights`

```python
@dataclass(frozen=True, slots=True)
class CaseInsights:
    case: str
    steps_total: int
    llm_steps: int
    tool_steps: int
    total_input_tokens: int
    total_output_tokens: int
    total_tokens: int
    recorded_cost_usd: float
    estimated_cost_usd: float
    cost_is_estimated: bool
    total_duration_ms: float
    llm_duration_ms: float
    tool_duration_ms: float
    overhead_duration_ms: float
    payload_bytes: int
    redactions_count: int
    models_used: tuple[str, ...]
    tools_used: dict[str, int]
    context_growth_factor: float | None
    steps: tuple[StepInsight, ...]
    findings: tuple[InsightFinding, ...]

    @property
    def effective_cost_usd(self) -> float: ...
    @property
    def warning_count(self) -> int: ...
    @property
    def slowest_step(self) -> StepInsight | None: ...
    @property
    def largest_step(self) -> StepInsight | None: ...

    def to_dict(self) -> dict[str, Any]: ...
```

`effective_cost_usd` uses the estimated total when any step cost was estimated,
otherwise the recorded total.

### `StepInsight`

```python
@dataclass(frozen=True, slots=True)
class StepInsight:
    index: int
    type: Literal["llm", "tool"]
    name: str
    model: str | None
    finish_reason: str | None
    input_tokens: int
    output_tokens: int
    cost_usd: float
    cost_estimated: bool
    duration_ms: float
    duration_pct: float
    request_bytes: int
    response_bytes: int
    total_bytes: int
    redactions: int
    duplicate_of: int | None = None
    context_delta_tokens: int | None = None

    def to_dict(self) -> dict[str, Any]: ...
```

Per-step telemetry. `duplicate_of` points at the first step with the same type,
name, and request fingerprint.

### `InsightFinding`

```python
@dataclass(frozen=True, slots=True)
class InsightFinding:
    severity: Literal["warning", "info"]
    code: str
    title: str
    detail: str
    step_index: int | None = None

    def to_dict(self) -> dict[str, Any]: ...
```

One diagnostic. See [Insights](capabilities.md#7-insights) for the code
catalogue and thresholds.

### `SuiteInsights`

```python
@dataclass(frozen=True, slots=True)
class SuiteInsights:
    cases_count: int
    total_steps: int
    total_llm_steps: int
    total_tool_steps: int
    total_input_tokens: int
    total_output_tokens: int
    total_tokens: int
    total_cost_usd: float
    total_duration_ms: float
    total_payload_bytes: int
    total_warnings: int
    cases: tuple[CaseInsights, ...]
    tools: tuple[ToolStats, ...]
    models_used: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]: ...
```

Suite aggregate. `ToolStats` has `name`, `calls`, `total_duration_ms`,
`avg_duration_ms`, and `total_response_bytes`.

## Diff

### `diff_cassettes`

```python
def diff_cassettes(
    left: Cassette,
    right: Cassette,
    *,
    left_label: str | None = None,
    right_label: str | None = None,
    pricing_overrides: Mapping[str, ModelPricing] | None = None,
) -> CassetteDiff: ...
```

Compare two cassettes. Steps are aligned by `(type, name)` with a sequence
matcher. Aligned steps are compared by request fingerprint, request payload, and
response payload. The diff includes metric deltas, a summary, and output diff.

### `CassetteDiff`

```python
@dataclass(frozen=True, slots=True)
class CassetteDiff:
    left_label: str
    right_label: str
    left_insights: CaseInsights
    right_insights: CaseInsights
    steps: tuple[StepDiff, ...]
    output_changed: bool
    output_diff: str
    steps_delta: int
    llm_steps_delta: int
    tool_steps_delta: int
    input_tokens_delta: int
    output_tokens_delta: int
    cost_usd_delta: float
    duration_ms_delta: float
    payload_bytes_delta: int
    summary: tuple[str, ...]

    @property
    def has_changes(self) -> bool: ...
    def to_dict(self) -> dict[str, Any]: ...
```

`has_changes` is true when the final output changed or any step status is not
`unchanged`. Metric-only deltas do not set it.

### `StepDiff`

```python
@dataclass(frozen=True, slots=True)
class StepDiff:
    status: Literal[
        "unchanged",
        "request_changed",
        "response_changed",
        "both_changed",
        "added",
        "removed",
    ]
    type: Literal["llm", "tool"]
    name: str
    left_index: int | None
    right_index: int | None
    input_tokens_delta: int
    output_tokens_delta: int
    cost_usd_delta: float
    duration_ms_delta: float
    request_diff: str = ""
    response_diff: str = ""
```

### `format_diff_text` / `format_diff_markdown`

```python
def format_diff_text(diff: CassetteDiff) -> str: ...
def format_diff_markdown(diff: CassetteDiff) -> str: ...
```

Render a diff for a terminal or a GitHub-flavored Markdown PR comment.

```python
from runlog import diff_cassettes, format_diff_text

diff = diff_cassettes(old, new)
print(format_diff_text(diff))
```

## Judge

### `judge_outputs`

```python
def judge_outputs(
    recorded: Any,
    new_output: Any,
    *,
    model: str = "gpt-4o-mini",
    api_key: str | None = None,
    threshold: float = 0.8,
    base_url: str | None = None,
) -> JudgeResult: ...
```

Call an OpenAI chat model to score semantic equivalence. Both outputs are
JSON-serialized into the prompt. The model must return JSON with `score` and
`reasoning`; the score is clamped to 0.0–1.0.

Raises `RunlogError` when the `openai` extra is missing, the response is not
text, or the response is invalid JSON.

### `JudgeResult`

```python
@dataclass(frozen=True, slots=True)
class JudgeResult:
    score: float
    reasoning: str
    model: str
    recorded_output: Any
    new_output: Any
    equivalent: bool
    threshold: float

    def to_dict(self) -> dict[str, Any]: ...
```

`equivalent` is `score >= threshold`.

## PR summaries

### `build_pr_summary`

```python
def build_pr_summary(
    base_cassettes: Mapping[str, Cassette],
    head_cassettes: Mapping[str, Cassette],
    *,
    base_label: str = "base",
    head_label: str = "head",
    warn_cassette_kb: int = 256,
    pricing_overrides: Mapping[str, ModelPricing] | None = None,
) -> PRSummary: ...
```

Compare two cassette maps. Keys are case names.

### `PRSummary`

```python
@dataclass(frozen=True, slots=True)
class PRSummary:
    base_label: str
    head_label: str
    base_suite: SuiteInsights
    head_suite: SuiteInsights
    added: tuple[str, ...]
    removed: tuple[str, ...]
    changed: tuple[CassetteDiff, ...]
    unchanged: tuple[str, ...]

    @property
    def has_changes(self) -> bool: ...
    @property
    def has_warnings(self) -> bool: ...
    def to_dict(self) -> dict[str, Any]: ...
```

`has_changes` covers added, removed, or changed cases. `has_warnings` reflects
the head suite's warning count.

### `format_pr_summary_markdown`

```python
def format_pr_summary_markdown(summary: PRSummary) -> str: ...
```

Render the PR comment, including the `<!-- runlog-pr-summary -->` marker.

### `load_cassettes_from_dir`

```python
def load_cassettes_from_dir(directory: Path) -> dict[str, Cassette]: ...
```

Load top-level `*.json` cassettes from a directory, keyed by case name. Invalid
files are skipped. A missing directory returns `{}`.

### `load_cassettes_from_git_ref`

```python
def load_cassettes_from_git_ref(
    ref: str,
    cassette_dir: Path,
    *,
    repo_root: Path | None = None,
) -> dict[str, Cassette]: ...
```

Load top-level cassettes as they existed at a git revision. Uses `git ls-tree`
and `git show`. Returns `{}` when the ref or directory cannot be read.

## Reports

### `render_html`

```python
def render_html(
    cassette: Cassette,
    *,
    warn_cassette_kb: int = 256,
    pricing_overrides: Mapping[str, ModelPricing] | None = None,
) -> str: ...
```

Return a standalone HTML report for one cassette.

### `render_suite_html`

```python
def render_suite_html(
    cassettes: Sequence[Cassette],
    *,
    warn_cassette_kb: int = 256,
    pricing_overrides: Mapping[str, ModelPricing] | None = None,
) -> str: ...
```

Return a standalone suite overview report.

```python
from pathlib import Path
from runlog.report import render_html
from runlog.storage import CassetteStore

cassette = CassetteStore(".runlog/cassettes").load("refund_question")
Path("report.html").write_text(render_html(cassette), encoding="utf-8")
```

## Watch

### `watch`

```python
def watch(
    cassette_dir: Path,
    *,
    pricing_overrides: Mapping[str, ModelPricing] | None = None,
    warn_cassette_kb: int = 256,
) -> None: ...
```

Block and print a compact insight line for each cassette file change. Requires
the optional `watchfiles` package (`watch` extra). Stops on Ctrl+C.

## Pricing

### `ModelPricing`

```python
@dataclass(frozen=True, slots=True)
class ModelPricing:
    input_per_1m: float
    output_per_1m: float
```

USD per 1M tokens.

### Pricing helpers

```python
DEFAULT_PRICING: dict[str, ModelPricing]


def extract_model_name(request: Any, response: Any = None) -> str | None: ...
def resolve_pricing(
    model: str,
    overrides: Mapping[str, ModelPricing] | None = None,
) -> ModelPricing | None: ...
def estimate_cost_usd(
    model: str | None,
    input_tokens: int,
    output_tokens: int,
    overrides: Mapping[str, ModelPricing] | None = None,
) -> float: ...
def enrich_usage(
    usage: Usage,
    *,
    request: Any = None,
    response: Any = None,
    overrides: Mapping[str, ModelPricing] | None = None,
) -> Usage: ...
```

`resolve_pricing` tries exact match, strips a provider prefix, then uses the
longest matching prefix. `enrich_usage` only fills a zero cost when tokens are
known.

## Initialization

### `init_project`

```python
def init_project(
    root: Path,
    *,
    cassette_dir: Path | None = None,
    with_action: bool = False,
    force: bool = False,
) -> InitResult: ...
```

Create the cassette directory and `.gitkeep`, append `[tool.runlog]` when
missing, and optionally write `.github/workflows/runlog.yml`. A custom
`cassette_dir` is reflected in the generated configuration.

### `InitResult`

```python
@dataclass(frozen=True, slots=True)
class InitResult:
    cassette_dir: Path
    pyproject_updated: bool
    workflow_path: Path | None
```

## Errors

All Runlog errors derive from `RunlogError`:

```python
from runlog.errors import (
    CassetteError,
    CassetteNotFound,
    ConfigError,
    RecordedStepError,
    RecordingError,
    ReplayMismatch,
    RunlogError,
)
```

| Error | Meaning |
|---|---|
| `ConfigError` | Invalid or missing configuration |
| `CassetteNotFound` | Requested cassette does not exist |
| `CassetteError` | Cassette malformed, unsafe, or unwritable |
| `ReplayMismatch` | Agent diverged from the recorded path |
| `RecordingError` | Run could not be recorded |
| `RecordedStepError` | A recorded step error is being replayed |

`RecordedStepError` also subclasses `RuntimeError`, so existing error-handling
code can catch it as a runtime error.

## Lower-level helpers

These are useful for custom adapters but are not part of the top-level
convenience exports:

```python
from runlog.cassette import jsonable, hash_request, validate_case_name
from runlog.recorder import CaseRunRecord, format_diff, redact
```

- `jsonable(value)` recursively converts common Python and SDK objects to
  JSON-safe values.
- `hash_request(payload)` returns the `sha256:` fingerprint of canonical JSON.
- `validate_case_name(value)` enforces the safe file-name pattern.
- `redact(value, patterns)` applies key and regex redaction.
- `format_diff(expected, actual, case=...)` renders a snapshot diff.
- `CaseRunRecord` is the case telemetry used by the pytest summary.
