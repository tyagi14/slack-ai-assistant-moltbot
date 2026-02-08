"""
main.py — Entry point for Moltbot.

This file wires all the components together and starts the app.
It's the "composition root" — the one place where all dependencies
are created and connected.

Startup sequence:
  1. Validate configuration (fail fast if secrets are missing).
  2. Initialize the memory system.
  3. Initialize the RAG retriever + indexer.
  4. Connect to MCP servers (GitHub, Notion).
  5. Build the tool registry.
  6. Create the agent.
  7. Set up the Slack app with event handlers.
  8. Start the scheduler (background jobs).
  9. Start the Slack app in Socket Mode.

To run:
  python main.py
"""

import asyncio
import logging
import sys

from slack_bolt.async_app import AsyncApp
from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler

from config import settings
from memory.manager import MemoryManager
from memory.heartbeat import HeartbeatRunner
from rag.indexer import SlackIndexer
from rag.retriever import SlackRetriever
from mcp_servers.client import MCPClient
from tools.slack_tools import SlackTools
from tools.github_tools import GitHubTools
from tools.notion_tools import NotionTools
from tools.registry import ToolRegistry
from agent.context import ContextBuilder
from agent.core import Agent
from slack_app.handlers import register_handlers
from scheduler.jobs import setup_scheduler

# ──────────────────────────────────────────────────────────
# Logging Configuration
# ──────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("moltbot")


async def main():
    """
    Main async function that boots the entire application.

    We use an async function (instead of doing everything at module level)
    because many of our components need an async context to initialize
    (MCP client, Slack client, etc.).
    """

    # ── Step 1: Validate configuration ────────────────────
    errors = settings.validate()
    if errors:
        for err in errors:
            logger.error(f"Config error: {err}")
        logger.error("Fix the above errors in your .env file and try again.")
        sys.exit(1)

    logger.info("Configuration validated ✓")

    # ── Step 2: Initialize memory ─────────────────────────
    memory = MemoryManager()
    logger.info("Memory system initialized ✓")

    # ── Step 3: Initialize RAG ────────────────────────────
    retriever = SlackRetriever()
    logger.info("RAG retriever initialized ✓")

    # ── Step 4: Create the Slack app ──────────────────────
    # We create the Slack app early because we need the client
    # for other components (indexer, heartbeat, tools).
    app = AsyncApp(token=settings.SLACK_BOT_TOKEN)
    # The async web client for making Slack API calls
    slack_client = app.client
    logger.info("Slack app created ✓")

    # ── Step 5: Initialize RAG indexer ────────────────────
    indexer = SlackIndexer(slack_client=slack_client)
    logger.info("RAG indexer initialized ✓")

    # ── Step 6: Connect MCP servers ───────────────────────
    mcp_client = MCPClient()
    await mcp_client.connect_all()
    logger.info("MCP servers connected ✓")

    # ── Step 7: Build tool registry ───────────────────────
    slack_tools = SlackTools(
        slack_client=slack_client,
        memory_manager=memory,
    )
    github_tools = GitHubTools(mcp_client=mcp_client)
    notion_tools = NotionTools(mcp_client=mcp_client)

    tool_registry = ToolRegistry(
        slack_tools=slack_tools,
        github_tools=github_tools,
        notion_tools=notion_tools,
    )
    logger.info(
        f"Tool registry built: {len(tool_registry.list_tool_names())} tools ✓"
    )

    # ── Step 8: Create the agent ──────────────────────────
    context_builder = ContextBuilder(
        memory=memory,
        retriever=retriever,
    )

    agent = Agent(
        tool_registry=tool_registry,
        context_builder=context_builder,
        memory=memory,
    )
    logger.info("Agent created ✓")

    # ── Step 9: Register Slack handlers ───────────────────
    register_handlers(app, agent)
    logger.info("Slack handlers registered ✓")

    # ── Step 10: Set up the scheduler ─────────────────────
    heartbeat = HeartbeatRunner(
        memory=memory,
        slack_client=slack_client,
    )

    scheduler = setup_scheduler(
        indexer=indexer,
        heartbeat=heartbeat,
        memory=memory,
    )
    scheduler.start()
    logger.info("Scheduler started ✓")

    # ── Step 11: Start the Slack app (Socket Mode) ────────
    handler = AsyncSocketModeHandler(app, settings.SLACK_APP_TOKEN)

    logger.info("=" * 50)
    logger.info("🤖 Moltbot is running!")
    logger.info("   Send a DM or @mention me in a channel.")
    logger.info("=" * 50)

    await handler.start_async()


# ──────────────────────────────────────────────────────────
# Entry point
# ──────────────────────────────────────────────────────────
if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Moltbot shutting down...")
