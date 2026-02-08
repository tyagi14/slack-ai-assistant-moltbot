"""
memory/heartbeat.py — Periodic heartbeat and reminder system.

The heartbeat runs on a timer (see scheduler/jobs.py) and does two things:

1. Checks for due reminders → sends them as DMs to the user.
2. Checks for scheduled messages → posts them to the target channel.

State is persisted in memory/store/heartbeat_state.json so that
reminders survive process restarts. The scheduler calls `run_heartbeat()`
at the configured interval (default: every 5 minutes).

Design note: This is a "pull" model — we check for due items on a timer
rather than scheduling each item independently. This is simpler and
means all timing logic is in one place.
"""

import logging
from datetime import datetime, timezone

from memory.manager import MemoryManager

logger = logging.getLogger(__name__)


class HeartbeatRunner:
    """
    Processes pending reminders and scheduled messages.

    The Slack client is injected so this module doesn't depend on
    the Slack app directly — making it easier to test.
    """

    def __init__(self, memory: MemoryManager, slack_client=None):
        self.memory = memory
        self.slack_client = slack_client

    async def run_heartbeat(self) -> dict:
        """
        Main heartbeat loop. Called periodically by the scheduler.

        Returns a summary dict of what was processed (useful for logging).
        """
        state = await self.memory.read_heartbeat_state()
        now = datetime.now(timezone.utc)

        summary = {
            "reminders_sent": 0,
            "messages_posted": 0,
            "errors": [],
        }

        # ── Process reminders ─────────────────────────────
        remaining_reminders = []
        for reminder in state.get("pending_reminders", []):
            due_at = datetime.fromisoformat(reminder["due_at"])
            if due_at <= now:
                try:
                    await self._send_reminder(reminder)
                    summary["reminders_sent"] += 1
                    await self.memory.append_daily_log(
                        f"Reminder sent: {reminder['message'][:60]}"
                    )
                except Exception as e:
                    logger.error(f"Failed to send reminder: {e}")
                    summary["errors"].append(str(e))
                    remaining_reminders.append(reminder)  # Retry next time
            else:
                remaining_reminders.append(reminder)

        # ── Process scheduled messages ────────────────────
        remaining_messages = []
        for msg in state.get("scheduled_messages", []):
            post_at = datetime.fromisoformat(msg["post_at"])
            if post_at <= now:
                try:
                    await self._post_scheduled_message(msg)
                    summary["messages_posted"] += 1
                    await self.memory.append_daily_log(
                        f"Scheduled message posted to {msg.get('channel')}"
                    )

                    # If the message has a daily recurrence, re-schedule it
                    # for the same time tomorrow.
                    if msg.get("recurrence") == "daily":
                        from datetime import timedelta
                        next_post = post_at + timedelta(days=1)
                        msg["post_at"] = next_post.isoformat()
                        remaining_messages.append(msg)

                except Exception as e:
                    logger.error(f"Failed to post scheduled message: {e}")
                    summary["errors"].append(str(e))
                    remaining_messages.append(msg)
            else:
                remaining_messages.append(msg)

        # ── Update state ──────────────────────────────────
        state["pending_reminders"] = remaining_reminders
        state["scheduled_messages"] = remaining_messages
        state["last_heartbeat"] = now.isoformat()
        await self.memory.write_heartbeat_state(state)

        if summary["reminders_sent"] or summary["messages_posted"]:
            logger.info(
                f"Heartbeat: {summary['reminders_sent']} reminders, "
                f"{summary['messages_posted']} messages"
            )

        return summary

    # ──────────────────────────────────────────────────────
    # Private delivery methods
    # ──────────────────────────────────────────────────────

    async def _send_reminder(self, reminder: dict) -> None:
        """Send a reminder as a DM to the user."""
        if not self.slack_client:
            logger.warning("No Slack client — reminder not sent")
            return

        channel = reminder.get("channel")
        if not channel:
            # Default: send as DM. We need the user's DM channel ID.
            # The calling code should have set this, but fall back to logging.
            logger.warning("Reminder has no channel — cannot deliver")
            return

        await self.slack_client.chat_postMessage(
            channel=channel,
            text=f"⏰ *Reminder:* {reminder['message']}",
        )

    async def _post_scheduled_message(self, msg: dict) -> None:
        """Post a scheduled message to the target channel."""
        if not self.slack_client:
            logger.warning("No Slack client — scheduled message not sent")
            return

        await self.slack_client.chat_postMessage(
            channel=msg["channel"],
            text=msg["text"],
        )
