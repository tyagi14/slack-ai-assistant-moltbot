"""
mcp_servers/notion_server.py — Notion MCP Server.

A standalone MCP server that exposes Notion operations as tools.
Like the GitHub server, it runs as a subprocess and communicates
via stdio using the MCP protocol.

Tools exposed:
  • create_page       → Create a new Notion page with content
  • search_pages      → Search for pages by title
  • append_to_page    → Append content blocks to an existing page

Notion API concepts:
  - Everything in Notion is a "block" (pages, paragraphs, headings, etc.)
  - Pages live under a "parent" (another page or a database)
  - The API uses a Bearer token (Internal Integration Token)

To test standalone:
  python -m mcp_servers.notion_server
"""

import os
import logging

from notion_client import Client as NotionClient
from notion_client import APIResponseError
from mcp.server.fastmcp import FastMCP

# ──────────────────────────────────────────────────────────
# Server Setup
# ──────────────────────────────────────────────────────────

mcp = FastMCP(
    "notion",
    description="Notion integration server — create and manage pages.",
)

logger = logging.getLogger(__name__)


def _get_notion_client() -> NotionClient:
    """Create a Notion client using the token from the environment."""
    token = os.environ.get("NOTION_API_KEY", "")
    if not token:
        raise ValueError(
            "NOTION_API_KEY is not set. "
            "Create an internal integration at https://www.notion.so/my-integrations"
        )
    return NotionClient(auth=token)


# ──────────────────────────────────────────────────────────
# Tool Definitions
# ──────────────────────────────────────────────────────────

@mcp.tool()
def create_page(
    parent_page_id: str,
    title: str,
    content: str = "",
) -> str:
    """
    Create a new Notion page under a parent page.

    Args:
        parent_page_id: The ID of the parent page (32-char hex string).
                        Find it in the page URL after the workspace name.
        title: The title of the new page.
        content: Plain text content for the page body.
                 Will be split into paragraph blocks.

    Returns:
        A confirmation message with the page URL.
    """
    try:
        notion = _get_notion_client()

        # ── Build the page content as Notion blocks ────────
        # Notion API requires content as an array of "block" objects.
        # We split the content into paragraphs and create one block each.
        children = []
        if content:
            paragraphs = content.split("\n\n")
            for para in paragraphs:
                if para.strip():
                    children.append({
                        "object": "block",
                        "type": "paragraph",
                        "paragraph": {
                            "rich_text": [
                                {
                                    "type": "text",
                                    "text": {"content": para.strip()},
                                }
                            ]
                        },
                    })

        # ── Create the page ────────────────────────────────
        page = notion.pages.create(
            parent={"page_id": parent_page_id},
            properties={
                "title": {
                    "title": [
                        {
                            "type": "text",
                            "text": {"content": title},
                        }
                    ]
                }
            },
            children=children,
        )

        page_url = page.get("url", "")
        return f"✅ Notion page created: {title}\nURL: {page_url}"

    except APIResponseError as e:
        return f"❌ Notion API error: {e.message}"
    except Exception as e:
        return f"❌ Error creating Notion page: {e}"


@mcp.tool()
def search_pages(query: str, limit: int = 5) -> str:
    """
    Search for Notion pages by title.

    Args:
        query: Search query string.
        limit: Maximum number of results to return.

    Returns:
        A formatted list of matching pages with titles and URLs.
    """
    try:
        notion = _get_notion_client()

        results = notion.search(
            query=query,
            filter={"property": "object", "value": "page"},
            page_size=limit,
        )

        pages = results.get("results", [])
        if not pages:
            return f"No pages found matching '{query}'."

        lines = []
        for page in pages:
            # Extract the title from the page properties
            title_prop = page.get("properties", {}).get("title", {})
            title_items = title_prop.get("title", [])
            title = title_items[0]["plain_text"] if title_items else "Untitled"
            url = page.get("url", "")
            lines.append(f"• {title}\n  {url}")

        return "\n".join(lines)

    except APIResponseError as e:
        return f"❌ Notion API error: {e.message}"
    except Exception as e:
        return f"❌ Error searching Notion: {e}"


@mcp.tool()
def append_to_page(page_id: str, content: str) -> str:
    """
    Append content blocks to an existing Notion page.

    Args:
        page_id: The ID of the page to append to.
        content: Plain text content to append.
                 Each double-newline-separated paragraph becomes a block.

    Returns:
        A confirmation message.
    """
    try:
        notion = _get_notion_client()

        children = []
        paragraphs = content.split("\n\n")
        for para in paragraphs:
            if para.strip():
                children.append({
                    "object": "block",
                    "type": "paragraph",
                    "paragraph": {
                        "rich_text": [
                            {
                                "type": "text",
                                "text": {"content": para.strip()},
                            }
                        ]
                    },
                })

        notion.blocks.children.append(block_id=page_id, children=children)
        return f"✅ Content appended to page {page_id}"

    except APIResponseError as e:
        return f"❌ Notion API error: {e.message}"
    except Exception as e:
        return f"❌ Error appending to page: {e}"


# ──────────────────────────────────────────────────────────
# Entry point
# ──────────────────────────────────────────────────────────
if __name__ == "__main__":
    mcp.run(transport="stdio")
