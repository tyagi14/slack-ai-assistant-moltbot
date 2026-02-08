"""
scheduler/jobs.py — Background job definitions for APScheduler.

This module defines all periodic and one-off jobs:
  • RAG indexing       → Re-index Slack channels on a timer
  • Heartbeat          → Check for due reminders and scheduled messages
  • (Future) Curation  → Distill daily logs into MEMORY.md

Architecture note:
  We use APScheduler's AsyncIOScheduler, which runs jobs inside the
  same asyncio event loop as the Slack app. This means:
    - No separate process or worker needed
    - Jobs can access the same objects (memory, slack client, etc.)
    - But: a long-running job will block other async tasks on that thread

  For production, you'd want to run heavy jobs (like indexing) in a
  thread pool or separate process. For this educational project, the
  in-process approach is simpler and sufficient.

Usage:
    from scheduler.jobs import setup_scheduler
    scheduler = setup_scheduler(indexer, heartbeat_runner, memory)
    scheduler.start()
"""

import asyncio
import logging
from datetime import datetime, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from config import settings
from memory.manager import MemoryManager
from memory.heartbeat import HeartbeatRunner
from rag.indexer import SlackIndexer

logger = logging.getLogger(__name__)


def setup_scheduler(
    indexer: SlackIndexer,
    heartbeat: HeartbeatRunner,
    memory: MemoryManager,
) -> AsyncIOScheduler:
    """
    Create and configure the APScheduler instance.

    This sets up all periodic jobs but does NOT start the scheduler.
    Call `scheduler.start()` after the Slack app is running.

    Args:
        indexer: The RAG indexer for re-indexing Slack channels.
        heartbeat: The heartbeat runner for processing reminders.
        memory: The memory manager for updating state.

    Returns:
        A configured (but not started) AsyncIOScheduler.
    """
    scheduler = AsyncIOScheduler()

    # ── RAG Indexing Job ──────────────────────────────────
    # Periodically re-indexes all channels the bot is in.
    # Frequency is configurable via RAG_INDEX_FREQUENCY_MINUTES.

    async def index_channels_job():
        """Periodic job: re-index all Slack channels."""
        logger.info("Starting scheduled RAG indexing...")
        try:
            results = await indexer.index_all_channels()
            total = sum(results.values())
            logger.info(f"RAG indexing complete: {total} new chunks across {len(results)} channels")

            # Update heartbeat state with last index time
            state = await memory.read_heartbeat_state()
            state["last_index_run"] = datetime.now(timezone.utc).isoformat()
            await memory.write_heartbeat_state(state)

        except Exception as e:
            logger.error(f"RAG indexing job failed: {e}")

    scheduler.add_job(
        index_channels_job,
        trigger="interval",
        minutes=settings.RAG_INDEX_FREQUENCY_MINUTES,
        id="rag_index",
        name="RAG Channel Indexing",
        # Run the first indexing 30 seconds after startup
        # (gives the Slack connection time to establish)
        next_run_time=datetime.now(timezone.utc),
    )

    # ── Heartbeat Job ─────────────────────────────────────
    # Checks for due reminders and scheduled messages.
    # Runs every HEARTBEAT_INTERVAL_MINUTES (default: 5 min).

    async def heartbeat_job():
        """Periodic job: process reminders and scheduled messages."""
        try:
            summary = await heartbeat.run_heartbeat()
            if summary["reminders_sent"] or summary["messages_posted"]:
                logger.info(f"Heartbeat: {summary}")
        except Exception as e:
            logger.error(f"Heartbeat job failed: {e}")

    scheduler.add_job(
        heartbeat_job,
        trigger="interval",
        minutes=settings.HEARTBEAT_INTERVAL_MINUTES,
        id="heartbeat",
        name="Heartbeat (reminders & scheduled messages)",
    )

    # ── Daily Log Rotation (optional) ─────────────────────
    # This is a placeholder for a future job that would
    # distill daily logs into MEMORY.md. For now, this is
    # done manually (the user curates MEMORY.md themselves).
    #
    # scheduler.add_job(
    #     curate_memory_job,
    #     trigger="cron",
    #     hour=0, minute=0,   # Run at midnight UTC
    #     id="memory_curation",
    #     name="Daily Memory Curation",
    # )

    logger.info(
        f"Scheduler configured: "
        f"indexing every {settings.RAG_INDEX_FREQUENCY_MINUTES}m, "
        f"heartbeat every {settings.HEARTBEAT_INTERVAL_MINUTES}m"
    )

    return scheduler
