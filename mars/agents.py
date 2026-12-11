# mars/agents.py
"""
Agents module containing all agent nodes (supervisor, researcher, writer, critiquer).
"""

import json
import os
import time

from dotenv import load_dotenv
from langchain_groq import ChatGroq
from langchain_tavily import TavilySearch

from mars.prompts import (
    critique_prompt_template,
    supervisor_prompt_template,
    writer_prompt_template,
)
from mars.mcp_tools import firecrawl_search
from mars.free_research import search_arxiv, search_crossref
from mars.retries import retry_call
from mars.telemetry import sanitize_error

# Load environment variables
load_dotenv()

# --- 1. Setup LLM and Tools ---

# Groq is initialized lazily so deterministic nodes and imports do not require
# API credentials. It is created only when an LLM-backed operation runs.
llm = None


def get_llm():
    """Return the shared Groq client, creating it on first use."""
    global llm
    if llm is None:
        api_key = os.environ.get("GROQ_API_KEY")
        if not api_key:
            return None
        llm = ChatGroq(
            model="openai/gpt-oss-120b",
            temperature=0.3,
            api_key=api_key,
            max_retries=0,
        )
    return llm

# Tavily is an optional fallback; Firecrawl MCP and scholarly APIs need no key.
tavily_tool = (
    TavilySearch(
        max_results=5,
        topic="general",
        include_answer=False,
        include_raw_content=False,
        search_depth="basic"
    )
    if os.environ.get("TAVILY_API_KEY")
    else None
)


def _call_llm(llm_obj, *args, _trace=None, _agent="llm", **kwargs):
    """Helper to call LLM or tool objects that may expose different APIs.

    Tries common method names in order: invoke, run, __call__.
    This increases compatibility across LangChain versions.
    """
    if hasattr(llm_obj, "invoke") and callable(llm_obj.invoke):
        def operation():
            return llm_obj.invoke(*args, **kwargs)
    elif hasattr(llm_obj, "run") and callable(llm_obj.run):
        def operation():
            return llm_obj.run(*args, **kwargs)
    elif callable(llm_obj):
        def operation():
            return llm_obj(*args, **kwargs)
    else:
        raise AttributeError("LLM/tool object has no invoke/run and is not callable")

    started = time.perf_counter()
    retry_count = 0

    def count_retry(error, attempt, delay):
        nonlocal retry_count
        retry_count += 1

    try:
        response = retry_call(operation, on_retry=count_retry)
    except Exception as error:
        if _trace:
            _trace.record_llm(
                _agent,
                "failed",
                (time.perf_counter() - started) * 1000,
                retry_count,
                error=sanitize_error(str(error)),
            )
        raise

    if _trace:
        usage = getattr(response, "usage_metadata", None) or {}
        if not usage:
            usage = getattr(response, "response_metadata", {}).get("token_usage", {})
        _trace.record_llm(
            _agent,
            "succeeded",
            (time.perf_counter() - started) * 1000,
            retry_count,
            input_tokens=usage.get("input_tokens", usage.get("prompt_tokens", 0)),
            output_tokens=usage.get("output_tokens", usage.get("completion_tokens", 0)),
        )
    return response


def is_approved_critique(critique: str) -> bool:
    """Accept only a critique whose explicit leading verdict is approval."""
    verdict = critique.strip().split(maxsplit=1)
    return bool(verdict and verdict[0].rstrip(":-").upper() == "APPROVED")


# --- 2. Create Agent Nodes ---

# ----------------- #
# SUPERVISOR NODE   #
# ----------------- #
def create_supervisor_chain():
    """Creates the supervisor decision chain."""
    def supervisor_invoke(state, trace=None):
        research = state.get("research_findings", [])
        research_text = "\n---\n".join(research) if research else "No research yet."

        # Get state info
        revision = state.get("revision_number", 0)
        has_research = len(research) > 0
        has_draft = bool(state.get("draft", "").strip())
        critique = state.get("critique_notes", "")

        # Deterministic decision logic FIRST (before calling LLM)
        # This ensures consistent workflow progression

        # 1. If critique says APPROVED, we're done
        if is_approved_critique(critique) and has_draft:
            print("Supervisor: Draft approved, ending workflow")
            return {
                "next_step": "END",
                "task_description": "Report approved and complete"
            }

        # 2. If no research yet, start with research
        if not has_research:
            print("Supervisor: No research yet, directing to researcher")
            return {
                "next_step": "researcher",
                "task_description": f"Research the topic: {state.get('main_task', '')}"
            }

        # 3. If we have research but no draft, create first draft
        if has_research and not has_draft:
            print("Supervisor: Have research, creating first draft")
            return {
                "next_step": "writer",
                "task_description": "Write the first draft based on research findings"
            }

        # 4. If we have a draft but no critique yet, send to critiquer
        if has_draft and not critique:
            print("Supervisor: Have draft, sending to critiquer")
            return {
                "next_step": "writer",  # This will trigger write -> critique flow
                "task_description": "Prepare draft for critique"
            }

        # 5. If we have critique with feedback (not approved), revise
        if critique and not is_approved_critique(critique) and revision < 3:
            print(f"Supervisor: Revision {revision}, sending back to writer")
            return {
                "next_step": "writer",
                "task_description": "Revise the draft based on critique feedback"
            }

        # 6. Max revisions reached
        if revision >= 3:
            print("Supervisor: Max revisions reached, ending")
            return {
                "next_step": "END",
                "task_description": "Maximum revisions reached, finalizing report"
            }

        # 7. Try LLM decision as fallback
        prompt = supervisor_prompt_template.format(
            main_task=state.get("main_task", ""),
            research_findings=research_text,
            draft=state.get("draft", "No draft yet."),
            critique_notes=critique if critique else "No critique yet.",
            revision_number=revision
        )

        try:
            response = _call_llm(
                get_llm(), prompt, _trace=trace, _agent="supervisor"
            )
            content = response.content if hasattr(response, 'content') else str(response)

            # Try to parse JSON
            text = content.strip()
            if text.startswith("```"):
                lines = text.split("\n")
                text = "\n".join([line_text for line_text in lines if not line_text.strip().startswith("```")])
            text = text.strip()

            decision = json.loads(text)

            if "next_step" in decision:
                return decision

        except Exception as e:
            print(f"LLM parsing error: {e}")

        # 8. Final fallback - continue with writer
        print("Supervisor: Using final fallback - continuing with writer")
        return {
            "next_step": "writer",
            "task_description": "Continue with draft creation"
        }

    return supervisor_invoke


# ----------------- #
# RESEARCHER NODE   #
# ----------------- #
def create_researcher_agent():
    """Creates a researcher agent that uses search."""

    def researcher_invoke(input_dict):
        """Search with Firecrawl MCP and use Tavily as an explicit fallback."""
        query = input_dict.get("input", "")

        if not query or query in ["Continue work", "Complete"]:
            query = "General research information"

        print(f"Researching: {query}")
        tool_events = []
        discovered_tools = []
        trace = input_dict.get("_trace")
        try:
            results = []
            try:
                firecrawl = firecrawl_search(query)
                discovered_tools = firecrawl.get("available_tools", [])
                tool_events.append({
                    "provider": "Firecrawl MCP",
                    **firecrawl["tool_call"],
                })
                results = _search_results(firecrawl.get("result", {}))
                provider = "Firecrawl"
            except Exception as error:
                print(f"Firecrawl MCP search unavailable: {sanitize_error(str(error))}")
                tool_events.append({
                    "provider": "Firecrawl MCP",
                    "name": "firecrawl_search",
                    "status": "failed",
                    "error": sanitize_error(str(error)),
                })
                provider = "Tavily"

            if not results and tavily_tool is None:
                tool_events.append({
                    "provider": "Tavily",
                    "name": "search",
                    "status": "skipped",
                    "error": "TAVILY_API_KEY is not configured",
                })
                provider = "Scholarly sources"

            if not results and tavily_tool is not None:
                started = time.perf_counter()
                tavily_retries = 0

                def count_tavily_retry(error, attempt, delay):
                    nonlocal tavily_retries
                    tavily_retries += 1

                try:
                    response = _invoke_tavily(
                        query, on_retry=count_tavily_retry
                    )
                except Exception as error:
                    tool_events.append({
                        "provider": "Tavily",
                        "name": "search",
                        "status": "failed",
                        "retry_count": tavily_retries,
                        "error": sanitize_error(str(error)),
                    })
                    raise
                tool_events.append({
                    "provider": "Tavily",
                    "name": "search",
                    "arguments": {"query": query},
                    "status": "succeeded",
                    "latency_ms": round((time.perf_counter() - started) * 1000, 2),
                    "retry_count": tavily_retries,
                })
                results = _search_results(response)
                provider = "Tavily"

            for provider_name, source_search in (
                ("arXiv", search_arxiv),
                ("Crossref", search_crossref),
            ):
                started = time.perf_counter()
                source_retries = 0

                def count_source_retry(error, attempt, delay):
                    nonlocal source_retries
                    source_retries += 1

                try:
                    scholarly_results = source_search(
                        query, on_retry=count_source_retry
                    )
                    results.extend(scholarly_results)
                    tool_events.append({
                        "provider": provider_name,
                        "name": f"{provider_name.lower()}_search",
                        "arguments": {"query": query, "limit": 3},
                        "status": "succeeded",
                        "result_count": len(scholarly_results),
                        "latency_ms": round(
                            (time.perf_counter() - started) * 1000, 2
                        ),
                        "retry_count": source_retries,
                    })
                except Exception as error:
                    print(
                        f"{provider_name} search unavailable: "
                        f"{sanitize_error(str(error))}"
                    )
                    tool_events.append({
                        "provider": provider_name,
                        "name": f"{provider_name.lower()}_search",
                        "status": "failed",
                        "retry_count": source_retries,
                        "error": sanitize_error(str(error)),
                    })

            sources = []
            evidence = []
            for result in results[:9]:
                url = result.get("url") or result.get("link")
                if not url:
                    continue
                source_id = f"S{len(sources) + 1}"
                title = result.get("title") or "Untitled"
                content = (
                    result.get("content")
                    or result.get("description")
                    or result.get("markdown")
                    or result.get("snippet")
                    or ""
                )
                sources.append({
                    "id": source_id,
                    "title": title,
                    "url": url,
                    "provider": result.get("provider", provider),
                })
                evidence.append(
                    f"[{source_id}] {title}\nSource: {url}\n{content[:1000]}"
                )

            if not evidence:
                raise RuntimeError(f"No verifiable search results found for: {query}")

            prior_context = input_dict.get("_prior_context", "")
            summary_prompt = f"""Based only on these search results about "{query}", summarize 5-7 key findings:

{chr(10).join(evidence)}

Previous research from this user's memory (context only; do not treat as new evidence):
{prior_context or "No prior research memory."}

Use the provided source IDs (for example [S1]) to support each factual bullet. Do not invent sources or claims absent from the current search results."""
            if input_dict.get("_raw_evidence"):
                summary = "\n\n".join(evidence)
            else:
                summary_response = _call_llm(
                    get_llm(), summary_prompt, _trace=trace, _agent="researcher"
                )
                summary = (
                    summary_response.content
                    if hasattr(summary_response, "content")
                    else str(summary_response)
                )
            if not summary:
                raise RuntimeError("Research summarizer returned an empty response")

            if trace:
                for event in tool_events:
                    trace.add_event({"kind": "tool", **event})

            return {
                "output": summary,
                "input": query,
                "sources": sources,
                "tool_events": tool_events,
                "discovered_tools": discovered_tools,
            }
        except Exception as error:
            print(f"Research error: {sanitize_error(str(error))}")
            if trace:
                for event in tool_events:
                    trace.add_event({"kind": "tool", **event})
            raise RuntimeError(
                f"Research failed for query: {query}: "
                f"{sanitize_error(str(error))}"
            ) from error

    return researcher_invoke


def _search_results(response):
    if isinstance(response, str):
        try:
            response = json.loads(response)
        except json.JSONDecodeError:
            return []
    if isinstance(response, dict):
        results = response.get("results", response.get("data", []))
        return results if isinstance(results, list) else []
    return []


def _invoke_tavily(query: str, on_retry=None):
    """Call Tavily using the first supported tool interface."""
    if tavily_tool is None:
        raise RuntimeError("Tavily fallback is not configured")
    if hasattr(tavily_tool, "invoke"):
        return retry_call(
            lambda: tavily_tool.invoke({"query": query}), on_retry=on_retry
        )
    if callable(tavily_tool):
        return retry_call(lambda: tavily_tool({"query": query}), on_retry=on_retry)
    if hasattr(tavily_tool, "run"):
        return retry_call(lambda: tavily_tool.run({"query": query}), on_retry=on_retry)
    if hasattr(tavily_tool, "_run"):
        return retry_call(lambda: tavily_tool._run(query), on_retry=on_retry)
    raise AttributeError("Tavily tool object has no invoke/run/_run or callable")


# ----------------- #
# WRITER NODE       #
# ----------------- #
def create_writer_chain():
    """Creates the writer chain."""
    def writer_invoke(state, trace=None):
        research = state.get("research_findings", [])
        research_text = "\n\n".join(research) if research else "No research available."
        sources = state.get("research_sources", [])
        source_text = "\n".join(
            f"[{source.get('id', 'unknown')}] {source.get('title', 'Untitled')} — "
            f"{source.get('url', '')}"
            for source in sources
        ) or "No evidence sources available."

        prompt = writer_prompt_template.format(
            main_task=state.get("main_task", ""),
            research_findings=research_text,
            research_sources=source_text,
            draft=state.get("draft", ""),
            critique_notes=state.get("critique_notes", "")
        )

        try:
            response = _call_llm(get_llm(), prompt, _trace=trace, _agent="writer")
            content = response.content if hasattr(response, 'content') else str(response)
            return content if content else "Draft in progress..."
        except Exception as e:
            print(f"Writer error: {e}")
            raise RuntimeError(f"Failed to generate draft: {e}") from e

    return writer_invoke


# ----------------- #
# CRITIQUE NODE     #
# ----------------- #
def create_critique_chain():
    """Creates the critique chain."""
    def critique_invoke(state, trace=None):
        draft = state.get("draft", "")
        revision_num = state.get("revision_number", 0)

        # Safety checks
        if len(draft.strip()) < 100:
            return "REVISIONS_REQUESTED - Draft is too short to evaluate reliably."

        if revision_num >= 3:
            return "MAX_REVISIONS_REACHED - Finalizing without approval."

        prompt = critique_prompt_template.format(
            main_task=state.get("main_task", ""),
            draft=draft
        )

        try:
            response = _call_llm(
                get_llm(), prompt, _trace=trace, _agent="critiquer"
            )
            content = response.content if hasattr(response, 'content') else str(response)
            if not content:
                raise RuntimeError("Critiquer returned an empty response")
            return content
        except Exception as e:
            print(f"Critique error: {e}")
            raise RuntimeError(f"Critique failed: {e}") from e

    return critique_invoke
