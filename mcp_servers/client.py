"""
mcp_servers/client.py — MCP Client that manages server connections.

This module is the bridge between the agent and the MCP servers.
It handles:
  1. Spawning MCP servers as subprocesses (stdio transport).
  2. Discovering what tools each server offers.
  3. Routing tool calls from the agent to the correct server.
  4. Graceful shutdown of all servers.

Architecture:
  The agent doesn't know which server a tool lives on. It just calls
  `mcp_client.call_tool("create_issue", {...})` and this module routes
  it to the GitHub MCP server automatically.

  ┌─────────┐    stdio    ┌──────────────────┐
  │  Agent   │ ◀────────▶ │  GitHub Server   │
  │          │            └──────────────────┘
  │  (this   │    stdio    ┌──────────────────┐
  │  client) │ ◀────────▶ │  Notion Server   │
  └─────────┘            └──────────────────┘
"""

import sys
import logging
from pathlib import Path
from contextlib import AsyncExitStack

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from config import settings

logger = logging.getLogger(__name__)

# Path to the MCP server scripts
_SERVERS_DIR = Path(__file__).resolve().parent


class MCPClient:
    """
    Manages connections to multiple MCP servers.

    Usage:
        client = MCPClient()
        async with client:
            tools = client.list_all_tools()
            result = await client.call_tool("create_issue", {...})
    """

    def __init__(self):
        # Maps tool names → (session, server_name) for routing
        self._tool_registry: dict[str, tuple[ClientSession, str]] = {}
        # All active sessions
        self._sessions: dict[str, ClientSession] = {}
        # AsyncExitStack manages the lifecycle of all connections
        self._exit_stack = AsyncExitStack()

    async def __aenter__(self):
        """Connect to all configured MCP servers."""
        await self.connect_all()
        return self

    async def __aexit__(self, *exc):
        """Disconnect from all MCP servers."""
        await self._exit_stack.aclose()

    async def connect_all(self) -> None:
        """
        Spawn and connect to all MCP servers.

        Each server is started as a subprocess. We discover its tools
        and register them in our routing table.
        """
        # ── Define the servers to connect to ──────────────
        # Each entry: (server_name, path_to_script, env_vars_needed)
        servers = [
            (
                "github",
                str(_SERVERS_DIR / "github_server.py"),
                {"GITHUB_PERSONAL_ACCESS_TOKEN": settings.GITHUB_PERSONAL_ACCESS_TOKEN},
            ),
            (
                "notion",
                str(_SERVERS_DIR / "notion_server.py"),
                {"NOTION_API_KEY": settings.NOTION_API_KEY},
            ),
        ]

        for name, script_path, env_vars in servers:
            # Skip servers whose credentials aren't configured
            if not all(env_vars.values()):
                logger.warning(
                    f"Skipping MCP server '{name}' — missing credentials. "
                    f"Set {list(env_vars.keys())} in your .env file."
                )
                continue

            try:
                await self._connect_server(name, script_path, env_vars)
                logger.info(f"Connected to MCP server: {name}")
            except Exception as e:
                logger.error(f"Failed to connect to MCP server '{name}': {e}")

    async def _connect_server(
        self,
        name: str,
        script_path: str,
        env_vars: dict[str, str],
    ) -> None:
        """
        Spawn a single MCP server and register its tools.

        The stdio_client context manager handles:
          - Starting the subprocess
          - Setting up stdin/stdout communication
          - JSON-RPC message framing
        """
        import os

        # Build environment for the subprocess
        # (inherit current env + add server-specific vars)
        server_env = {**os.environ, **env_vars}

        server_params = StdioServerParameters(
            command=sys.executable,       # Use the same Python interpreter
            args=[script_path],
            env=server_env,
        )

        # stdio_client is an async context manager that returns
        # (read_stream, write_stream) — we wrap them in a ClientSession
        transport = await self._exit_stack.enter_async_context(
            stdio_client(server_params)
        )
        read_stream, write_stream = transport

        session = await self._exit_stack.enter_async_context(
            ClientSession(read_stream, write_stream)
        )

        # Initialize the MCP session (handshake)
        await session.initialize()

        # Discover tools and register them
        tools_result = await session.list_tools()
        for tool in tools_result.tools:
            self._tool_registry[tool.name] = (session, name)
            logger.debug(f"Registered MCP tool: {tool.name} (from {name})")

        self._sessions[name] = session

    def list_all_tools(self) -> list[dict]:
        """
        Return OpenAI-compatible function schemas for all MCP tools.

        This is called by the tool registry to merge MCP tools with
        direct tools (like Slack tools) into one unified list.
        """
        tools = []
        for tool_name, (session, server_name) in self._tool_registry.items():
            # We'll build the schema when we need it — for now, return names
            tools.append({
                "name": tool_name,
                "server": server_name,
            })
        return tools

    async def get_tool_schemas(self) -> list[dict]:
        """
        Fetch full tool schemas from all connected servers.

        Returns OpenAI function-calling compatible schemas.
        """
        schemas = []
        seen = set()

        for name, session in self._sessions.items():
            try:
                tools_result = await session.list_tools()
                for tool in tools_result.tools:
                    if tool.name not in seen:
                        seen.add(tool.name)
                        schemas.append({
                            "type": "function",
                            "function": {
                                "name": tool.name,
                                "description": tool.description or "",
                                "parameters": tool.inputSchema,
                            },
                        })
            except Exception as e:
                logger.error(f"Failed to list tools from {name}: {e}")

        return schemas

    async def call_tool(self, tool_name: str, arguments: dict) -> str:
        """
        Route a tool call to the appropriate MCP server.

        Args:
            tool_name: The name of the tool to call.
            arguments: The arguments to pass to the tool.

        Returns:
            The tool's response as a string.
        """
        if tool_name not in self._tool_registry:
            return f"❌ Unknown MCP tool: {tool_name}"

        session, server_name = self._tool_registry[tool_name]

        try:
            result = await session.call_tool(tool_name, arguments)

            # MCP returns a list of content blocks — we concatenate text ones
            text_parts = []
            for content in result.content:
                if hasattr(content, "text"):
                    text_parts.append(content.text)

            return "\n".join(text_parts) if text_parts else "Tool returned no text."

        except Exception as e:
            logger.error(f"MCP tool call failed ({tool_name}): {e}")
            return f"❌ MCP tool error: {e}"

    def is_mcp_tool(self, tool_name: str) -> bool:
        """Check if a tool name belongs to an MCP server."""
        return tool_name in self._tool_registry
