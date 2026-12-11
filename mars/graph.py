# mars/graph.py
"""
LangGraph state schema and edge definition.
"""

import operator
import time
from typing import Annotated, TypedDict

from langgraph.graph import END, StateGraph
from langchain_core.runnables import RunnableConfig

from mars.agents import (
    create_critique_chain,
    create_researcher_agent,
    create_supervisor_chain,
    create_writer_chain,
    is_approved_critique,
)
from mars.telemetry import sanitize_error

# --- 1. Define the State ---

class ResearchState(TypedDict):
    """State for the research workflow."""
    main_task: str
    research_findings: Annotated[list[str], operator.add]
    research_sources: Annotated[list[dict], operator.add]
    tool_events: Annotated[list[dict], operator.add]
    available_tools: list[dict]
    prior_context: str
    draft: str
    critique_notes: str
    revision_number: int
    next_step: str
    current_sub_task: str

# --- 2. Initialize Chains and Agents ---

supervisor_chain = create_supervisor_chain()
researcher_agent = create_researcher_agent()
writer_chain = create_writer_chain()
critique_chain = create_critique_chain()

# --- 3. Define Graph Nodes ---

def supervisor_node(state: ResearchState, config: RunnableConfig | None = None) -> dict:
    """Supervisor decides the next step."""
    print("\n=== SUPERVISOR ===")

    trace = (config or {}).get("configurable", {}).get("trace")
    started = time.perf_counter()
    try:
        decision = supervisor_chain(state, trace=trace)
    except Exception as error:
        if trace:
            trace.add_event({
                "kind": "agent",
                "agent": "supervisor",
                "status": "failed",
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                "error": sanitize_error(str(error)),
            })
        raise
    if trace:
        trace.add_event({
            "kind": "agent",
            "agent": "supervisor",
            "status": "succeeded",
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        })

    next_step = decision.get("next_step", "researcher")
    task_desc = decision.get("task_description", "Continue work")

    print(f"Decision: {next_step}")
    print(f"Task: {task_desc}")

    return {
        "next_step": next_step,
        "current_sub_task": task_desc,
    }

def research_node(state: ResearchState, config: RunnableConfig | None = None) -> dict:
    """Research node that gathers information."""
    print("\n=== RESEARCHER ===")

    sub_task = state.get("current_sub_task", state.get("main_task"))
    print(f"Researching: {sub_task}")

    # researcher_agent is a Python callable (function), not an object with `.invoke`.
    # Call it directly and expect a dict return value.
    trace = (config or {}).get("configurable", {}).get("trace")
    started = time.perf_counter()
    try:
        result = researcher_agent({
            "input": sub_task,
            "_trace": trace,
            "_prior_context": state.get("prior_context", ""),
        })
    except Exception as error:
        if trace:
            trace.add_event({
                "kind": "agent",
                "agent": "researcher",
                "status": "failed",
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                "error": sanitize_error(str(error)),
            })
        raise
    findings = result.get("output", "")
    if not findings.strip():
        raise RuntimeError("Researcher returned no evidence")
    print(f"Found: {str(findings)[:100]}...")
    if trace:
        trace.add_event({
            "kind": "agent",
            "agent": "researcher",
            "status": "succeeded",
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        })

    return {
        "research_findings": [findings],
        "research_sources": result.get("sources", []),
        "tool_events": result.get("tool_events", []),
        "available_tools": result.get("discovered_tools", []),
    }

def write_node(state: ResearchState, config: RunnableConfig | None = None) -> dict:
    """Writer node that creates or revises draft."""
    print("\n=== WRITER ===")

    trace = (config or {}).get("configurable", {}).get("trace")
    started = time.perf_counter()
    try:
        draft = writer_chain(state, trace=trace)
    except Exception as error:
        if trace:
            trace.add_event({
                "kind": "agent",
                "agent": "writer",
                "status": "failed",
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                "error": sanitize_error(str(error)),
            })
        raise
    if trace:
        trace.add_event({
            "kind": "agent",
            "agent": "writer",
            "status": "succeeded",
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        })
    print(f"Draft created: {len(draft)} characters")

    return {
        "draft": draft,
        "revision_number": state.get("revision_number", 0) + 1
    }

def critique_node(state: ResearchState, config: RunnableConfig | None = None) -> dict:
    """Critique node that reviews the draft."""
    print("\n=== CRITIQUER ===")

    trace = (config or {}).get("configurable", {}).get("trace")
    started = time.perf_counter()
    try:
        critique = critique_chain(state, trace=trace)
    except Exception as error:
        if trace:
            trace.add_event({
                "kind": "agent",
                "agent": "critiquer",
                "status": "failed",
                "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                "error": sanitize_error(str(error)),
            })
        raise
    if trace:
        trace.add_event({
            "kind": "agent",
            "agent": "critiquer",
            "status": "succeeded",
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        })
    print(f"Critique: {critique[:100]}...")

    is_approved = is_approved_critique(critique)

    if is_approved:
        print("✓ Draft APPROVED")
        return {
            "critique_notes": "APPROVED",
            "next_step": "END"
        }
    else:
        print("✗ Revisions needed")
        return {
            "critique_notes": critique,
            "next_step": "writer"
        }

# --- 4. Build the Graph ---

def build_graph():
    """Constructs and compiles the LangGraph workflow."""

    workflow = StateGraph(ResearchState)

    # Add nodes
    workflow.add_node("supervisor", supervisor_node)
    workflow.add_node("researcher", research_node)
    workflow.add_node("writer", write_node)
    workflow.add_node("critiquer", critique_node)

    # Set entry point
    workflow.set_entry_point("supervisor")

    # Add edges
    workflow.add_edge("researcher", "supervisor")
    workflow.add_edge("writer", "critiquer")
    workflow.add_edge("critiquer", "supervisor")

    # Add conditional edges from supervisor
    workflow.add_conditional_edges(
        "supervisor",
        lambda state: state.get("next_step", "researcher"),
        {
            "researcher": "researcher",
            "writer": "writer",
            "END": END
        }
    )

    # Compile the graph
    app = workflow.compile()
    return app

# Create the compiled graph
app = build_graph()
