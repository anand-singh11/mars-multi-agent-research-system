# app.py

import os
import time
import uuid

import streamlit as st
from dotenv import load_dotenv
from sqlalchemy.exc import SQLAlchemyError

from mars.evidence import verify_citations
from mars.telemetry import RunTrace, sanitize_error

# Load environment variables
load_dotenv()

# --- Page Configuration ---
st.set_page_config(
    page_title="Multi-Agent Research Assistant",
    page_icon="🧠",
    layout="wide"
)


def _config_value(name: str) -> str | None:
    value = os.environ.get(name)
    if value:
        return value
    try:
        secrets = st.secrets
        if not secrets.load_if_toml_exists():
            return None
        value = secrets.get(name)
    except FileNotFoundError:
        return None
    return str(value) if value else None


@st.cache_resource
def _get_store(database_url: str | None):
    from mars.storage import ResearchStore

    return ResearchStore(database_url)


# --- Check for API Keys ---
def check_api_keys():
    """Check if required API keys are present."""
    groq_key = _config_value("GROQ_API_KEY")

    if not groq_key:
        st.error(
            "GROQ_API_KEY is required. Configure it in Streamlit secrets "
            "or a local .env file. TAVILY_API_KEY is an optional fallback."
        )
        return False

    st.success("Groq API key loaded. Tavily is an optional search fallback.")
    return True

# --- Header ---
st.title("Multi-Agent Research Assistant")
st.markdown("""
Welcome to your intelligent research assistant!
Enter a research topic, and a team of AI agents will collaborate to produce a comprehensive report.

**Agent Team:**
- **Supervisor**: Manages the workflow and coordinates tasks
- **Researcher**: Gathers information using web search
- **Writer**: Creates and revises the research report
- **Critiquer**: Reviews drafts and provides feedback
""")

st.divider()


# --- Check API Keys ---
if not check_api_keys():
    st.stop()

for secret_name in (
    "GROQ_API_KEY",
    "TAVILY_API_KEY",
    "FIRECRAWL_API_KEY",
    "DATABASE_URL",
):
    secret_value = _config_value(secret_name)
    if secret_value:
        os.environ[secret_name] = secret_value

# --- Main Application ---
st.header("Start Your Research")

# User input
topic = st.text_input(
    "Enter your research topic:",
    placeholder="e.g., Impact of quantum computing on cybersecurity",
    key="topic_input"
)

# Sidebar configuration
with st.sidebar:
    st.header("Configuration")
    max_iterations = st.slider(
        "Max Workflow Iterations",
        min_value=5,
        max_value=25,
        value=15,
        help="Maximum number of agent interactions"
    )

    st.divider()
    st.subheader("How it works")
    st.markdown("""
    1. **Supervisor** analyzes the task
    2. **Researcher** gathers information
    3. **Writer** creates a draft
    4. **Critiquer** reviews quality
    5. Loop continues until approved
    """)
    st.divider()
    st.subheader("Agent evaluation")
    st.caption(
        "The live benchmark runs two fixed topics through both strategies and uses "
        "Groq plus research tools."
    )
    run_benchmark = st.button("Run live benchmark", use_container_width=True)

if run_benchmark:
    from mars.benchmark import run_live_benchmark

    with st.spinner("Running the live single-agent vs multi-agent benchmark..."):
        try:
            benchmark = run_live_benchmark()
        except (RuntimeError, ImportError) as error:
            st.error(f"Benchmark could not run: {sanitize_error(str(error))}")
        else:
            st.subheader("Single-agent vs multi-agent benchmark")
            st.caption(
                "Two fixed topics; live provider and research-tool calls are included. "
                "Task completion requires a non-trivial report with valid citation "
                "provenance; multi-agent critique approval is shown separately."
            )
            for strategy, values in benchmark["summary"].items():
                with st.expander(strategy.title(), expanded=True):
                    cols = st.columns(6)
                    cols[0].metric(
                        "Task completion",
                        f"{values['task_completion_rate']:.0%}",
                    )
                    cols[1].metric(
                        "Tool success",
                        f"{values['tool_call_success_rate']:.0%}",
                    )
                    cols[2].metric("Input tokens", values["input_tokens"])
                    cols[3].metric("Output tokens", values["output_tokens"])
                    cols[4].metric(
                        "Mean latency",
                        f"{values['mean_latency_ms'] / 1000:.1f}s",
                    )
                    cols[5].metric("Retries", values["retry_count"])
                    if values["critique_approval_rate"] is not None:
                        st.metric(
                            "Critique approval",
                            f"{values['critique_approval_rate']:.0%}",
                        )
            with st.expander("Benchmark run details"):
                st.json(benchmark["runs"])

# Start button
if st.button("Start Research", type="primary", use_container_width=True):
    if not topic:
        st.error("Please enter a research topic.")
    else:
        from mars import app

        database_url = _config_value("DATABASE_URL")
        memory_scope = _config_value("MARS_MEMORY_SCOPE")
        if not memory_scope:
            if "mars_memory_scope" not in st.session_state:
                st.session_state["mars_memory_scope"] = str(uuid.uuid4())
            memory_scope = st.session_state["mars_memory_scope"]
        try:
            store = _get_store(database_url)
            prior_runs = store.recent_memory(memory_scope)
        except (SQLAlchemyError, ImportError, ValueError) as error:
            if not database_url:
                raise
            st.warning(
                "Configured research storage is unavailable "
                f"({type(error).__name__}). "
                "Continuing with local SQLite storage for this session."
            )
            store = _get_store("sqlite:///mars_research.db")
            prior_runs = store.recent_memory(memory_scope)
        prior_context = "\n\n".join(
            f"Previous topic: {run['task']}\n"
            f"Prior report excerpt: {run['report'][:1000]}\n"
            f"Previously used sources: "
            f"{', '.join(source.get('url', '') for source in run['sources'][:5])}"
            for run in prior_runs
        )

        # Define the initial state
        initial_state = {
            "main_task": topic,
            "research_findings": [],
            "research_sources": [],
            "tool_events": [],
            "available_tools": [],
            "prior_context": prior_context,
            "draft": "",
            "critique_notes": "",
            "revision_number": 0,
            "next_step": "",
            "current_sub_task": ""
        }

        # Configuration
        trace = RunTrace()
        config = {
            "recursion_limit": max_iterations,
            "configurable": {"trace": trace},
        }

        st.info("Agents are starting their work...")

        # Create containers for live updates
        progress_bar = st.progress(0)
        status_placeholder = st.empty()
        progress_container = st.container()

        # ---------------------------------------------------------------
        # IMPORTANT: LangGraph .stream() yields only per-node DELTAS,
        # not the full accumulated state. We manually merge each delta
        # into full_state so fields written by earlier nodes (e.g. `draft`
        # from writer) remain accessible after later nodes (e.g. supervisor)
        # overwrite unrelated keys.
        # ---------------------------------------------------------------
        full_state = dict(initial_state)
        full_state["research_findings"] = []  # will be extended, not replaced
        full_state["research_sources"] = []
        full_state["tool_events"] = []

        step_count = 0
        workflow_completed = False

        try:
            with progress_container:
                st.subheader("Agent Activity Log")

                for step in app.stream(initial_state, config=config):
                    step_count += 1
                    progress_bar.progress(min(step_count / max_iterations, 1.0))

                    # Each step is {node_name: node_output_delta}
                    node_name = next(iter(step))
                    node_output = step[node_name]

                    # Merge delta into running full_state
                    for key, value in node_output.items():
                        if key in {"research_findings", "research_sources", "tool_events"} and isinstance(value, list):
                            # Uses operator.add annotation — extend, don't replace
                            full_state[key].extend(value)
                        else:
                            full_state[key] = value

                    # Display node output
                    with st.container():
                        col1, col2 = st.columns([3, 1])
                        with col1:
                            st.markdown(f"### Agent: `{node_name.upper()}`")
                        with col2:
                            st.caption(f"Step {step_count}")

                        if node_name == "supervisor":
                            next_step = node_output.get("next_step", "N/A")
                            task = node_output.get("current_sub_task", "N/A")
                            st.markdown(f"**Decision:** {next_step}")
                            st.markdown(f"**Task:** {task}")

                        elif node_name == "researcher":
                            findings = node_output.get("research_findings", [])
                            if findings:
                                latest = findings[-1]
                                st.success("Research completed")
                                preview_length = 300
                                if len(latest) > preview_length:
                                    st.markdown("**Research Preview:**")
                                    st.info(latest[:preview_length] + "...")
                                    with st.expander(f"Show Full Research (Step {step_count})"):
                                        st.markdown(latest)
                                else:
                                    st.info(latest)
                            discovered = node_output.get("available_tools", [])
                            if discovered:
                                st.caption(
                                    "Discovered MCP tools: "
                                    + ", ".join(tool["name"] for tool in discovered)
                                )
                            events = node_output.get("tool_events", [])
                            if events:
                                with st.expander("Tool call details", expanded=True):
                                    for event in events:
                                        st.markdown(
                                            f"**{event.get('provider', 'Tool')} / "
                                            f"{event.get('name', 'unknown')}** — "
                                            f"{event.get('status', 'unknown')}"
                                        )
                                        if event.get("arguments"):
                                            st.json(event["arguments"])
                                        if event.get("latency_ms") is not None:
                                            st.caption(
                                                f"Latency: {event['latency_ms']} ms; "
                                                f"retries: {event.get('retry_count', 0)}"
                                            )
                                        if event.get("error"):
                                            st.error(event["error"])
                        elif node_name == "writer":
                            draft = node_output.get("draft", "")
                            revision = node_output.get("revision_number", 0)
                            st.success(f"Draft {revision} generated ({len(draft)} chars)")
                            preview_length = 400
                            if len(draft) > preview_length:
                                st.markdown("**Draft Preview:**")
                                st.info(draft[:preview_length] + "...")
                                with st.expander(f"Show Full Draft (Step {step_count})"):
                                    st.markdown(draft)
                            else:
                                st.info(draft)

                        elif node_name == "critiquer":
                            critique = node_output.get("critique_notes", "")
                            if critique.strip().upper() == "APPROVED":
                                st.success("Draft APPROVED!")
                            else:
                                st.warning("Revisions requested")
                            preview_length = 300
                            if len(critique) > preview_length:
                                st.markdown("**Critique Preview:**")
                                st.info(critique[:preview_length] + "...")
                                with st.expander(f"Show Full Critique (Step {step_count})"):
                                    st.markdown(critique)
                            else:
                                st.info(critique)

                        st.divider()

                    time.sleep(0.3)

            workflow_completed = True
            status_placeholder.success("Research Complete!")
            progress_bar.progress(1.0)

            print(f"Workflow done. Steps: {step_count}, Draft: {len(full_state.get('draft',''))} chars, Findings: {len(full_state.get('research_findings',[]))}")

        except Exception as e:
            status_placeholder.error("Error occurred")
            st.error(f"An error occurred: {sanitize_error(str(e))}")

        # --- Display Final Report ---
        st.divider()

        final_draft = full_state.get("draft", "").strip()
        evidence_check = verify_citations(
            final_draft, full_state.get("research_sources", [])
        )
        task_success = (
            workflow_completed
            and full_state.get("critique_notes", "").strip().upper() == "APPROVED"
            and bool(final_draft and len(final_draft) > 50)
            and evidence_check["passed"]
        )
        metrics = trace.summary(task_success=task_success)

        try:
            store.save_run(
                run_id=trace.run_id,
                scope=memory_scope,
                task=topic,
                status="completed" if task_success else "failed",
                report=final_draft,
                sources=full_state.get("research_sources", []),
                trace=metrics,
            )
        except SQLAlchemyError as error:
            st.error(
                "Could not persist run history "
                f"({type(error).__name__}); the report is still available."
            )

        st.subheader("Run Metrics")
        metric_cols = st.columns(5)
        metric_cols[0].metric(
            "Task complete", "Yes" if metrics["task_success"] else "No"
        )
        metric_cols[1].metric(
            "Tool success",
            f"{metrics['tool_success_rate']:.0%}",
            help=f"{metrics['tool_calls']} traced tool calls",
        )
        metric_cols[2].metric("Input tokens", metrics["input_tokens"])
        metric_cols[3].metric("Output tokens", metrics["output_tokens"])
        metric_cols[4].metric("Latency", f"{metrics['duration_ms'] / 1000:.1f}s")
        st.caption(
            f"Evidence provenance: {'passed' if evidence_check['passed'] else 'failed'} — "
            f"{evidence_check['scope']}"
        )
        if not evidence_check["passed"]:
            st.warning(
                "Citation checks failed. The report must cite source IDs such as [S1], "
                "and each cited ID must resolve to a valid source URL."
            )
        with st.expander("Agent and tool trace"):
            st.json(metrics["events"])
        if prior_runs:
            st.caption(f"Loaded {len(prior_runs)} prior research memories for this profile.")
        if store.is_remote:
            st.caption("Run history and memory are connected to the configured database.")
        else:
            st.warning(
                "Using local SQLite memory. On Streamlit Community Cloud this is not "
                "durable across app restarts; configure DATABASE_URL in Streamlit secrets "
                "to use managed PostgreSQL."
            )
        if not database_url:
            st.caption(
                "Memory is private to this Streamlit browser session by default. "
                "Set MARS_MEMORY_SCOPE only for a trusted single-user deployment."
            )

        if final_draft and len(final_draft) > 50:
            st.header("Final Research Report")

            with st.container():
                st.markdown(final_draft)

            st.divider()

            col1, col2 = st.columns(2)

            with col1:
                st.subheader("Report Statistics")
                st.metric("Revisions", full_state.get("revision_number", 0))
                st.metric("Research Sources", len(full_state.get("research_sources", [])))
                st.metric("Word Count", len(final_draft.split()))
                st.metric("Character Count", len(final_draft))

            with col2:
                st.subheader("Research Findings")
                research = full_state.get("research_findings", [])
                if research:
                    with st.expander("View all research data", expanded=False):
                        for idx, finding in enumerate(research, 1):
                            st.markdown(f"**Finding {idx}:**")
                            st.write(finding)
                            if idx < len(research):
                                st.divider()
                else:
                    st.info("No research findings available")
                sources = full_state.get("research_sources", [])
                if sources:
                    st.subheader("Evidence Sources")
                    for source in sources:
                        st.markdown(
                            f"- [{source['id']}: {source['title']}]({source['url']}) "
                            f"({source['provider']})"
                        )

            st.download_button(
                label="Download Report",
                data=final_draft,
                file_name=f"research_report_{topic.replace(' ', '_')}.txt",
                mime="text/plain",
                use_container_width=True
            )
        else:
            st.error("No report was generated. Please try again.")
            with st.expander("Debug: View Final State"):
                st.json({k: (v if not isinstance(v, list) else f"[{len(v)} items]") for k, v in full_state.items()})

# Footer
st.divider()
st.markdown(
    "<div style='text-align: center; color: gray;'>"
    "<p>Powered by LangChain, LangGraph, Groq, Firecrawl MCP, Tavily, arXiv & Crossref</p>"
    "</div>",
    unsafe_allow_html=True
)
