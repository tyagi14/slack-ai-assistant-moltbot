"""
tools/github_tools.py — GitHub tool definitions for the agent.

These are thin wrappers that route calls through the MCP client
to the GitHub MCP server. The actual implementation lives in
mcp_servers/github_server.py.

Why this indirection?
  → The tool registry needs a uniform interface. MCP tools need to
    go through the MCP client, while Slack tools call the API directly.
    This module gives GitHub tools the same shape as Slack tools.

The tool schemas here must match the MCP server's tool definitions.
If you add a tool to the GitHub MCP server, add a corresponding
entry here so the agent can discover it.
"""

import logging

logger = logging.getLogger(__name__)


class GitHubTools:
    """
    GitHub operations routed through the MCP client.

    The MCP client is injected — this class never talks to
    GitHub directly.
    """

    def __init__(self, mcp_client=None):
        self.mcp_client = mcp_client

    async def create_repository(
        self,
        name: str,
        description: str = "",
        private: bool = False,
    ) -> str:
        """
        Create a new GitHub repository.

        Args:
            name: Repository name.
            description: Short description.
            private: Whether the repo should be private.
        """
        if not self.mcp_client:
            return "❌ MCP client not available — GitHub server not connected."

        return await self.mcp_client.call_tool("create_repository", {
            "name": name,
            "description": description,
            "private": private,
        })

    async def create_issue(
        self,
        repo_name: str,
        title: str,
        body: str = "",
        labels: list[str] | None = None,
    ) -> str:
        """
        Create a GitHub issue on a repository.

        Args:
            repo_name: Full repo name (e.g., "username/repo").
            title: Issue title.
            body: Issue description.
            labels: Optional label names.
        """
        if not self.mcp_client:
            return "❌ MCP client not available — GitHub server not connected."

        return await self.mcp_client.call_tool("create_issue", {
            "repo_name": repo_name,
            "title": title,
            "body": body,
            "labels": labels or [],
        })

    async def list_issues(
        self,
        repo_name: str,
        state: str = "open",
        limit: int = 10,
    ) -> str:
        """
        List issues on a GitHub repository.

        Args:
            repo_name: Full repo name.
            state: "open", "closed", or "all".
            limit: Max issues to return.
        """
        if not self.mcp_client:
            return "❌ MCP client not available — GitHub server not connected."

        return await self.mcp_client.call_tool("list_issues", {
            "repo_name": repo_name,
            "state": state,
            "limit": limit,
        })

    async def get_repository(self, repo_name: str) -> str:
        """
        Get details about a GitHub repository.

        Args:
            repo_name: Full repo name.
        """
        if not self.mcp_client:
            return "❌ MCP client not available — GitHub server not connected."

        return await self.mcp_client.call_tool("get_repository", {
            "repo_name": repo_name,
        })
