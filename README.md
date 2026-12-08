# Multi-Agent Research Assistant

A Streamlit application that combines web search and language models in a LangGraph workflow to produce research reports. The user enters a topic, watches agent activity, reviews the generated report, and can download it as a text file.

## Features

- Four cooperating workflow nodes: supervisor, researcher, writer, and critiquer.
- Tavily web search and Groq-hosted language model calls.
- Live progress, per-agent output previews, and a final report with a download button.
- Report statistics: revision count, research-finding count, word count, and character count.
- Writer model failures include the provider error message in Streamlit to help diagnose access, quota, and configuration problems.

## How the workflow works

1. The **supervisor** checks the workflow state and selects the next step.
2. The **researcher** searches Tavily and summarizes the returned results with the language model.
3. The **writer** creates or revises the report using the research findings and critique.
4. The **critiquer** reviews the draft and either approves it or returns feedback.
5. The workflow ends on approval or when the revision limit is reached.

The supervisor uses deterministic state checks for normal workflow transitions, with an LLM-based decision as a fallback. The graph and agent prompts are defined in `mars/graph.py`, `mars/agents.py`, and `mars/prompts.py`.

## Project metrics and limits

| Metric | Value | Source / meaning |
| --- | ---: | --- |
| Workflow nodes | 4 | Supervisor, researcher, writer, critiquer |
| Maximum Tavily results requested | 5 | Configured on the Tavily tool |
| Search results formatted for the research summary | Up to 3 | First three results are included |
| Maximum writer passes | 3 | Initial draft plus up to 2 revisions |
| Workflow iteration control | 5–25; default 15 | User-configurable Streamlit slider |
| Report length target | 800–1,500 words | Writer prompt target, not a guaranteed limit |

The UI's “Research Sources” statistic counts stored research findings (researcher outputs), not individual source URLs. Word and character counts are calculated from the final report.

## Requirements

- Python 3.12 or later (declared in `pyproject.toml`)
- A Groq API key
- A Tavily API key

The application currently configures the Groq model `openai/gpt-oss-120b`. Model access and rate limits depend on the Groq account and may change; see the [Groq model catalog](https://console.groq.com/docs/models).

## Setup and run locally

Install [uv](https://docs.astral.sh/uv/) and synchronize the project and development dependencies:

```bash
uv sync --group dev
```

Set the required environment variables (or put them in a root-level `.env` file):

```dotenv
GROQ_API_KEY=your_groq_api_key
TAVILY_API_KEY=your_tavily_api_key
```

Start the app:

```bash
uv run streamlit run app.py
```

The app is then available at `http://localhost:8501`.

## Tests and quality checks

Run the test suite and linter:

```bash
uv run pytest tests/ -v --tb=short
uv run ruff check .
```

The tests mock Groq and Tavily calls; they validate workflow and helper behavior without making live API requests.

**Latest local test snapshot:** 18 passed, 1 warning (1.58 seconds). This run used Python 3.11.13, below the project's declared Python 3.12 minimum, so it is a useful local regression check but not a supported-version verification. Coverage was not measured because `pytest-cov` was unavailable in the active interpreter.

## Deployment

Deploy with [Streamlit Community Cloud](https://share.streamlit.io/) by connecting this GitHub repository, selecting the `main` branch and `app.py`, and deploying the app. When deploying, make sure `GROQ_API_KEY` and `TAVILY_API_KEY` are available as environment variables: the application reads them through `os.environ` (and loads them from a root-level `.env` file when running locally). On other hosts, configure the same environment variables in the service settings.

The root `Procfile` provides a generic Streamlit launch command for hosts that support Procfiles:

```text
streamlit run app.py --server.port $PORT --server.address 0.0.0.0
```

There is no repository-managed CI/CD workflow. For an app connected to GitHub, Streamlit Community Cloud manages deployment and can redeploy when changes are pushed to the configured branch.

## Repository layout

```text
.
├── app.py                    # Streamlit user interface
├── mars/
│   ├── agents.py             # Supervisor, researcher, writer, and critiquer logic
│   ├── graph.py              # LangGraph state, nodes, and routing
│   └── prompts.py            # Agent prompts
├── tests/
│   ├── test_agents_unit.py   # Agent and helper unit tests
│   └── test_tools.py         # Researcher and helper tests
├── scripts/
│   └── visualize_graph.py    # Optional workflow diagram generator
├── assets/
│   └── research_graph.png    # Workflow diagram
├── Procfile
├── pyproject.toml
├── requirements.txt
└── uv.lock
```
