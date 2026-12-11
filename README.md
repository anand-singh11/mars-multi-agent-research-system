# MARS: Multi-Agent Research System

MARS is a Streamlit research assistant built with LangGraph. It discovers research tools, gathers web and scholarly evidence, drafts and critiques a report, checks citation provenance, and records run telemetry and scoped memory.

## Features

- **Multi-agent workflow:** supervisor, researcher, writer, and critiquer nodes.
- **MCP tools:** discovers Firecrawl MCP capabilities at runtime and calls the allowlisted `firecrawl_search` tool. Tavily is used as a fallback if Firecrawl is unavailable.
- **Free scholarly sources:** bounded searches against arXiv and Crossref supplement web results.
- **Persistent run history and memory:** SQLAlchemy-backed SQLite for local development or PostgreSQL for hosted deployments. Completed reports are retrieved as prior context only; they are not treated as fresh evidence.
- **Retries and recovery:** transient LLM, MCP, Tavily, arXiv, and Crossref failures use bounded retries. Permanent failures surface instead of being presented as successful research.
- **Evaluation and tracing:** reports task completion, tool/LLM success, token usage when returned by the provider, latency, retries, and per-call trace details.
- **Evidence provenance check:** verifies that report citation IDs such as `[S1]` resolve to collected source records with HTTP(S) URLs. This is a deterministic provenance check, not a verification of factual truth.
- **Single-agent vs multi-agent benchmark:** an explicit live benchmark button runs two fixed topics through a one-call synthesis baseline and the LangGraph workflow. Both strategies use the same search tools; only the multi-agent strategy adds the researcher-model summary, supervisor, critique, and revision stages. Clicking it makes live provider and research-tool calls and may consume quotas or credits.

## Workflow

1. The supervisor routes work through research, writing, review, and revision.
2. The researcher queries Firecrawl MCP (then Tavily if needed), arXiv, and Crossref, recording source IDs and tool-call outcomes.
3. The writer uses the collected source IDs and URLs to produce a cited report.
4. The critiquer requests revisions or approves the report.
5. Before marking a task complete, MARS checks workflow approval, report length, citation IDs, and source URL provenance.
6. Run metrics and report/source records are stored. Recent completed reports can inform later prompts as historical context.

## Measured metrics

| Metric | Measurement |
| --- | --- |
| Task completion rate | Normal app: workflow ended with critique approval, a non-trivial report, and passing citation provenance. Benchmark: non-trivial report and passing citation provenance for both strategies. |
| Tool-call success rate | Successful traced tool calls divided by all traced tool calls |
| LLM success rate | Successful traced model calls divided by all traced model calls |
| Token consumption | Input/output usage reported by the model provider; shown as zero if usage metadata is unavailable |
| Execution latency | Wall-clock duration for the run; benchmark comparison reports mean duration per strategy |
| Retries | Transient-error retry attempts recorded during traced model/tool operations |
| Critique approval | Reported separately for the multi-agent benchmark; single-agent benchmark has no separate critique stage |
| Evidence verification | Presence of citations that resolve to source IDs with HTTP(S) URLs; does not establish semantic accuracy |

Benchmark results depend on the selected providers, network conditions, and current model/tool availability. The live benchmark is opt-in and uses two fixed topics; it is not run during app startup or tests. Automated benchmark-metric tests use mocked result records.

## Single-agent vs. multi-agent showcase

The in-app benchmark compares the same fixed topics and the same research tools, making the workflow structure the main controlled difference:

| Strategy | Implementation | Additional quality stage | Benchmark metrics shown |
| --- | --- | --- | --- |
| Single-agent | Research tools collect evidence, then one writer call produces the report | None; no separate supervisor or critique pass | Task completion, tool success, input/output tokens, latency, retries |
| Multi-agent | Researcher summarizes evidence, supervisor routes work, writer drafts, and critiquer reviews/revises | Explicit critique and up to three revision cycles | Same metrics plus critique approval rate and the complete agent/tool trace |

The benchmark reports per-strategy totals and means rather than presenting provider call counts as a quality guarantee:

| Metric | Single-agent | Multi-agent |
| --- | --- | --- |
| Task-completion criterion | Report longer than 50 characters with passing citation provenance | Same criterion, plus completed workflow execution |
| Critique approval | Not applicable | Separate `workflow_approved` result and approval rate |
| Tool-call success | Successful tool calls / traced tool calls | Successful tool calls / traced tool calls |
| Resource use | Aggregate input/output tokens | Aggregate input/output tokens |
| Reliability | Recorded retry count | Recorded retry count |
| Latency | Mean wall-clock latency across two fixed tasks | Mean wall-clock latency across two fixed tasks |

### Verified benchmark smoke test

An automated benchmark smoke test uses mocked search and model results so it is fast and reproducible. On that mocked one-topic run:

| Strategy | Task completion | Evidence check | Benchmark behavior |
| --- | --- | --- | --- |
| Single-agent | 100% | Passed | One evidence-collection pass and writer synthesis |
| Multi-agent | 100% | Passed | LangGraph writer/critique stream completed with `APPROVED` |

These are deterministic mock results, not claims about live provider quality. Groq response quality, Firecrawl/Tavily/arXiv/Crossref availability, network latency, token usage, and live task completion will vary. Use the **Run live benchmark** button in the app for current provider-specific results.

## Requirements and setup

- Python 3.12 or later
- Groq API key
- Optional: Tavily API key (search fallback)
- Optional: Firecrawl API key (the hosted Firecrawl MCP endpoint can be attempted without one)
- Optional: PostgreSQL URL for durable hosted memory

Install dependencies using [uv](https://docs.astral.sh/uv/):

```bash
uv sync --group dev
```

For local development, create a root `.env`:

```dotenv
GROQ_API_KEY=your_groq_api_key
TAVILY_API_KEY=your_tavily_api_key
# Optional
FIRECRAWL_API_KEY=your_firecrawl_api_key
DATABASE_URL=postgresql://user:password@host:5432/database
```

Run the app:

```bash
uv run streamlit run app.py
```

### Streamlit secrets

On Streamlit Community Cloud, add secrets in the app settings rather than committing credentials:

```toml
GROQ_API_KEY = "..."
TAVILY_API_KEY = "..." # optional fallback
FIRECRAWL_API_KEY = "..." # optional
DATABASE_URL = "postgresql://..." # recommended for durable hosted history
```

The app also reads these values from environment variables. Without `DATABASE_URL`, it uses local SQLite (`mars_research.db`), which is not durable across Streamlit Community Cloud restarts. A managed PostgreSQL URL enables persistent run records.

Memory scope defaults to a random Streamlit browser-session scope to avoid exposing one user's research to another. To re-use memory across sessions, configure both `DATABASE_URL` and `MARS_MEMORY_SCOPE` only for a trusted, private single-user deployment; a shared static scope can expose stored research between users. For public or multi-user deployments, add authenticated user identity and use it as the memory scope before enabling cross-session memory.

The Firecrawl MCP endpoint is configured as `https://mcp.firecrawl.dev/v2/mcp`. An optional `FIRECRAWL_MCP_URL` environment variable can override it. The webhook signing secret is not an MCP endpoint or API key and is not required for this app.

## Tests and quality checks

All automated tests use mocks for external providers and do not make live API calls:

```bash
uv run pytest tests/ -v --tb=short
uv run ruff check .
```

Tests cover agent failure handling, MCP/Tavily behavior, scholarly-source parsing, retry policy, citation provenance, storage scoping, and benchmark metric aggregation. Live benchmark behavior requires provider credentials and is intentionally not exercised by tests.

## Problem, fix, and impact

**Problem:** provider clients were initialized eagerly when `mars.agents` was imported. The Groq client therefore tried to read `GROQ_API_KEY` during module import and test collection, before unit tests could patch external classes. The project virtual environment could also run an isolated pytest executable that did not add the repository root to `sys.path`, producing `ModuleNotFoundError: No module named 'mars'` collection failures.

**Fix:** `mars/agents.py` now creates and caches the Groq client lazily through `get_llm()`, only when an LLM-backed operation actually needs it. Deterministic supervisor decisions and research tools that require no LLM can work without provider initialization. The project also sets `pythonpath = ["."]` in pytest configuration, so repository imports are consistent for both `pytest` and `python -m pytest`.

**Impact:** test imports and mocked unit tests no longer depend on a real API key, collection is reliable across the project and virtual-environment pytest entrypoints, and the app retains explicit configuration checks before live research runs. This removed the import-time credential failure while preserving real Groq calls for actual user requests.

**Latest verification:** **41 tests passed** under Python 3.12.16, `ruff check .` passed, and Python compilation passed. External calls remain mocked, so this verification does not validate live provider credentials or service availability.

## Deployment

Connect this repository to [Streamlit Community Cloud](https://share.streamlit.io/), select the `main` branch and `app.py`, and configure the required secrets. Pushes to the connected branch can trigger Streamlit redeployment. The repository does not include GitHub Actions workflows.

## Repository layout

```text
.
├── app.py
├── mars/
│   ├── agents.py
│   ├── benchmark.py
│   ├── evidence.py
│   ├── free_research.py
│   ├── graph.py
│   ├── mcp_tools.py
│   ├── prompts.py
│   ├── retries.py
│   ├── storage.py
│   └── telemetry.py
├── tests/
├── scripts/
├── assets/
├── pyproject.toml
├── requirements.txt
└── uv.lock
```
