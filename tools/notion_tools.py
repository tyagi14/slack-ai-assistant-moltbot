"""
tools/notion_tools.py — Notion tool definitions for the agent.

Same pattern as github_tools.py — thin wrappers that route calls
through the MCP client to the Notion MCP server.
"""

import logging

logger = logging.getLogger(__name__)


class NotionTools:
    """
    Notion operations routed through the MCP client.
    """

    def __init__(self, mcp_client=None):
        self.mcp_client = mcp_client

    async def create_page(
        self,
        parent_page_id: str,
        title: str,
        content: str = "",
    ) -> str:
        """
        Create a new Notion page under a parent page.

        Args:
            parent_page_id: The parent page ID.
            title: Page title.
            content: Plain text content for the page body.
        """
        if not self.mcp_client:
            return "❌ MCP client not available — Notion server not connected."

        return await self.mcp_client.call_tool("create_page", {
            "parent_page_id": parent_page_id,
            "title": title,
            "content": content,
        })

    async def search_pages(self, query: str, limit: int = 5) -> str:
        """
        Search for Notion pages by title.

        Args:
            query: Search query string.
            limit: Max results to return.
        """
        if not self.mcp_client:
            return "❌ MCP client not available — Notion server not connected."

        return await self.mcp_client.call_tool("search_pages", {
            "query": query,
            "limit": limit,
        })

    async def append_to_page(self, page_id: str, content: str) -> str:
        """
        Append content to an existing Notion page.

        Args:
            page_id: The page ID to append to.
            content: Plain text content to append.
        """
        if not self.mcp_client:
            return "❌ MCP client not available — Notion server not connected."

        return await self.mcp_client.call_tool("append_to_page", {
            "page_id": page_id,
            "content": content,
        })
