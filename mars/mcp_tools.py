"""MCP client helpers for discovering and calling Firecrawl tools."""

import asyncio
import json
import os
import time
from typing import Any

from mars.retries import is_transient_error

FIRECRAWL_MCP_URL = "https://mcp.firecrawl.dev/v2/mcp"
_ALLOWED_FIRECRAWL_TOOLS = {"firecrawl_search", "firecrawl_scrape", "firecrawl_parse"}


def _tool_name(tool: Any) -> str:
    return tool.name if hasattr(tool, "name") else tool["name"]


def _tool_description(tool: Any) -> str:
    return tool.description if hasattr(tool, "description") else tool.get("description", "")


def _tool_schema(tool: Any) -> dict:
    schema = tool.inputSchema if hasattr(tool, "inputSchema") else tool.get("inputSchema", {})
    return schema if isinstance(schema, dict) else {}


def _search_arguments(tool: Any, query: str) -> dict:
    properties = _tool_schema(tool).get("properties", {})
    arguments = {"query": query}
    if "limit" in properties:
        arguments["limit"] = 5
    if "lang" in properties:
        arguments["lang"] = "en"
    return arguments


def _serialize_result(result: Any) -> Any:
    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        return structured

    text_chunks = [
        item.text
        for item in getattr(result, "content", [])
        if getattr(item, "type", None) == "text" and getattr(item, "text", None)
    ]
    text = "\n".join(text_chunks)
    if not text:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"text": text}


async def _async_search(query: str, url: str, api_key: str | None) -> dict:
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    headers = {"Authorization": f"Bearer {api_key}"} if api_key else None
    retries = 0
    for attempt in range(1, 4):
        started = time.perf_counter()
        try:
            async with streamablehttp_client(url, headers=headers) as (
                read_stream,
                write_stream,
                _,
            ):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    discovered = await session.list_tools()
                    tool = next(
                        (
                            candidate
                            for candidate in discovered.tools
                            if _tool_name(candidate) == "firecrawl_search"
                        ),
                        None,
                    )
                    available = [
                        {
                            "name": _tool_name(candidate),
                            "description": _tool_description(candidate),
                        }
                        for candidate in discovered.tools
                        if _tool_name(candidate) in _ALLOWED_FIRECRAWL_TOOLS
                    ]
                    if tool is None:
                        raise RuntimeError(
                            "Firecrawl MCP server did not expose firecrawl_search"
                        )

                    arguments = _search_arguments(tool, query)
                    result = await session.call_tool(
                        _tool_name(tool), arguments=arguments
                    )
                    if getattr(result, "isError", False):
                        raise RuntimeError("Firecrawl MCP search tool returned an error")

                    payload = _serialize_result(result)
                    return {
                        "available_tools": available,
                        "tool_call": {
                            "name": _tool_name(tool),
                            "arguments": arguments,
                            "status": "succeeded",
                            "latency_ms": round(
                                (time.perf_counter() - started) * 1000, 2
                            ),
                            "retry_count": retries,
                        },
                        "result": payload,
                    }
        except Exception as error:
            if attempt == 3 or not is_transient_error(error):
                raise
            retries += 1
            await asyncio.sleep(0.25 * (2 ** (attempt - 1)))

    raise RuntimeError("Firecrawl MCP search ended without a result")


def firecrawl_search(query: str) -> dict:
    """Discover the Firecrawl MCP search tool and execute it for a query."""
    url = os.environ.get("FIRECRAWL_MCP_URL", FIRECRAWL_MCP_URL)
    api_key = os.environ.get("FIRECRAWL_API_KEY")
    return asyncio.run(_async_search(query, url, api_key))
