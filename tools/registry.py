"""
tools/registry.py — Central Tool Registry.

This module is the single source of truth for all tools available
to the agent. It:

  1. Collects tools from all sources (Slack, GitHub/MCP, Notion/MCP).
  2. Generates OpenAI function-calling schemas for each tool.
  3. Routes tool calls to the correct handler at execution time.

The agent (agent/core.py) uses this registry to:
  - Get the list of tool schemas to send to the OpenAI API.
  - Execute a tool call returned by the LLM.

Design note: We use a simple dict-based registry rather than a
decorator pattern. This makes it explicit which tools are available
and easy to add/remove tools without magic.
"""

import json
import logging
from typing import Any, Callable

from tools.slack_tools import SlackTools
from tools.github_tools import GitHubTools
from tools.notion_tools import NotionTools

logger = logging.getLogger(__name__)


class ToolRegistry:
    """
    Manages all tools available to the agent.

    Each tool is registered with:
      - A unique name (string)
      - An OpenAI function-calling schema (dict)
      - A handler function (async callable)
    """

    def __init__(
        self,
        slack_tools: SlackTools,
        github_tools: GitHubTools,
        notion_tools: NotionTools,
    ):
        self.slack_tools = slack_tools
        self.github_tools = github_tools
        self.notion_tools = notion_tools

        # ── Build the registry ────────────────────────────
        # Maps tool_name → (handler_fn, schema_dict)
        self._tools: dict[str, tuple[Callable, dict]] = {}
        self._register_all_tools()

    def _register_all_tools(self) -> None:
        """Register every tool with its schema and handler."""

        # ── Slack Tools ───────────────────────────────────
        self._register(
            name="fetch_channel_messages",
            description=(
                "Fetch recent messages from a Slack channel. "
                "Use this to retrieve conversation history for summarization or analysis."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "channel_id": {
                        "type": "string",
                        "description": "The Slack channel ID (e.g., C01234ABCDE).",
                    },
                    "hours": {
                        "type": "integer",
                        "description": "How many hours back to look (default: 24).",
                        "default": 24,
                    },
                },
                "required": ["channel_id"],
            },
            handler=self.slack_tools.fetch_channel_messages,
        )

        self._register(
            name="post_message",
            description="Post a message to a Slack channel.",
            parameters={
                "type": "object",
                "properties": {
                    "channel_id": {
                        "type": "string",
                        "description": "The target Slack channel ID.",
                    },
                    "text": {
                        "type": "string",
                        "description": "The message text (Slack markdown supported).",
                    },
                },
                "required": ["channel_id", "text"],
            },
            handler=self.slack_tools.post_message,
        )

        self._register(
            name="schedule_reminder",
            description=(
                "Schedule a reminder to be sent after a delay. "
                "The reminder will be delivered as a Slack message."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "channel_id": {
                        "type": "string",
                        "description": "Where to send the reminder (channel or DM ID).",
                    },
                    "message": {
                        "type": "string",
                        "description": "The reminder message text.",
                    },
                    "minutes_from_now": {
                        "type": "integer",
                        "description": "Minutes until the reminder fires (default: 5).",
                        "default": 5,
                    },
                },
                "required": ["channel_id", "message"],
            },
            handler=self.slack_tools.schedule_reminder,
        )

        self._register(
            name="schedule_channel_message",
            description=(
                "Schedule a recurring or one-time message to be posted "
                "at a specific time of day (UTC)."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "channel_id": {
                        "type": "string",
                        "description": "The target channel ID.",
                    },
                    "text": {
                        "type": "string",
                        "description": "The message text.",
                    },
                    "hour": {
                        "type": "integer",
                        "description": "Hour of day in UTC (0-23). Default: 10.",
                        "default": 10,
                    },
                    "minute": {
                        "type": "integer",
                        "description": "Minute of hour. Default: 0.",
                        "default": 0,
                    },
                    "recurrence": {
                        "type": "string",
                        "enum": ["daily", "once"],
                        "description": "Recurrence pattern. Default: daily.",
                        "default": "daily",
                    },
                },
                "required": ["channel_id", "text"],
            },
            handler=self.slack_tools.schedule_channel_message,
        )

        self._register(
            name="list_channels",
            description="List all Slack channels the bot is a member of.",
            parameters={"type": "object", "properties": {}},
            handler=self.slack_tools.list_channels,
        )

        self._register(
            name="save_to_memory",
            description=(
                "Save an important fact, decision, or preference to long-term memory. "
                "Use this when the user shares something worth remembering."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "entry": {
                        "type": "string",
                        "description": "The text to remember.",
                    },
                    "section": {
                        "type": "string",
                        "description": (
                            "Which MEMORY.md section to file it under. "
                            "Options: 'Decisions & Commitments', 'Recurring Preferences', "
                            "'Important Facts', 'Project Notes'."
                        ),
                        "default": "Important Facts",
                    },
                },
                "required": ["entry"],
            },
            handler=self.slack_tools.save_to_memory,
        )

        # ── GitHub Tools (via MCP) ────────────────────────
        self._register(
            name="create_repository",
            description="Create a new GitHub repository.",
            parameters={
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Repository name.",
                    },
                    "description": {
                        "type": "string",
                        "description": "Short description of the repository.",
                        "default": "",
                    },
                    "private": {
                        "type": "boolean",
                        "description": "Whether the repo should be private.",
                        "default": False,
                    },
                },
                "required": ["name"],
            },
            handler=self.github_tools.create_repository,
        )

        self._register(
            name="create_issue",
            description="Create a GitHub issue on a repository.",
            parameters={
                "type": "object",
                "properties": {
                    "repo_name": {
                        "type": "string",
                        "description": 'Full repo name (e.g., "username/repo").',
                    },
                    "title": {
                        "type": "string",
                        "description": "Issue title.",
                    },
                    "body": {
                        "type": "string",
                        "description": "Issue body (Markdown).",
                        "default": "",
                    },
                    "labels": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Label names to apply.",
                        "default": [],
                    },
                },
                "required": ["repo_name", "title"],
            },
            handler=self.github_tools.create_issue,
        )

        self._register(
            name="list_issues",
            description="List issues on a GitHub repository.",
            parameters={
                "type": "object",
                "properties": {
                    "repo_name": {
                        "type": "string",
                        "description": "Full repo name.",
                    },
                    "state": {
                        "type": "string",
                        "enum": ["open", "closed", "all"],
                        "default": "open",
                    },
                    "limit": {
                        "type": "integer",
                        "default": 10,
                    },
                },
                "required": ["repo_name"],
            },
            handler=self.github_tools.list_issues,
        )

        self._register(
            name="get_repository",
            description="Get details about a GitHub repository.",
            parameters={
                "type": "object",
                "properties": {
                    "repo_name": {
                        "type": "string",
                        "description": "Full repo name.",
                    },
                },
                "required": ["repo_name"],
            },
            handler=self.github_tools.get_repository,
        )

        # ── Notion Tools (via MCP) ────────────────────────
        self._register(
            name="create_notion_page",
            description="Create a new Notion page under a parent page.",
            parameters={
                "type": "object",
                "properties": {
                    "parent_page_id": {
                        "type": "string",
                        "description": "The parent page ID (32-char hex).",
                    },
                    "title": {
                        "type": "string",
                        "description": "Page title.",
                    },
                    "content": {
                        "type": "string",
                        "description": "Plain text content for the page.",
                        "default": "",
                    },
                },
                "required": ["parent_page_id", "title"],
            },
            handler=self.notion_tools.create_page,
        )

        self._register(
            name="search_notion_pages",
            description="Search for Notion pages by title.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Search query.",
                    },
                    "limit": {
                        "type": "integer",
                        "default": 5,
                    },
                },
                "required": ["query"],
            },
            handler=self.notion_tools.search_pages,
        )

        self._register(
            name="append_to_notion_page",
            description="Append content to an existing Notion page.",
            parameters={
                "type": "object",
                "properties": {
                    "page_id": {
                        "type": "string",
                        "description": "The Notion page ID.",
                    },
                    "content": {
                        "type": "string",
                        "description": "Text content to append.",
                    },
                },
                "required": ["page_id", "content"],
            },
            handler=self.notion_tools.append_to_page,
        )

    def _register(
        self,
        name: str,
        description: str,
        parameters: dict,
        handler: Callable,
    ) -> None:
        """Register a single tool."""
        schema = {
            "type": "function",
            "function": {
                "name": name,
                "description": description,
                "parameters": parameters,
            },
        }
        self._tools[name] = (handler, schema)

    # ──────────────────────────────────────────────────────
    # Public API
    # ──────────────────────────────────────────────────────

    def get_schemas(self) -> list[dict]:
        """
        Return all tool schemas in OpenAI function-calling format.

        This list is passed directly to the OpenAI API's `tools` parameter.
        """
        return [schema for _, schema in self._tools.values()]

    async def execute(self, tool_name: str, arguments: dict[str, Any]) -> str:
        """
        Execute a tool by name with the given arguments.

        Args:
            tool_name: The name of the tool to execute.
            arguments: The arguments (already parsed from JSON).

        Returns:
            The tool's result as a string.
        """
        if tool_name not in self._tools:
            return f"❌ Unknown tool: {tool_name}"

        handler, _ = self._tools[tool_name]

        try:
            result = await handler(**arguments)
            logger.info(f"Tool '{tool_name}' executed successfully")
            return result
        except TypeError as e:
            # Common error: wrong arguments
            logger.error(f"Tool '{tool_name}' argument error: {e}")
            return f"❌ Invalid arguments for {tool_name}: {e}"
        except Exception as e:
            logger.error(f"Tool '{tool_name}' failed: {e}")
            return f"❌ Tool error ({tool_name}): {e}"

    def list_tool_names(self) -> list[str]:
        """Return the names of all registered tools."""
        return list(self._tools.keys())
