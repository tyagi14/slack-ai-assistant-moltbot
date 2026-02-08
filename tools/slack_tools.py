"""
tools/slack_tools.py — Slack API tools for the agent.

These tools give the agent direct access to Slack operations.
Unlike GitHub/Notion tools (which go through MCP), Slack tools
call the Slack API directly because the Slack client is already
available in the main process (no need for a separate server).

Each function follows a contract:
  - Takes simple, JSON-serializable arguments
  - Returns a string result (success message or error)
  - Handles its own errors gracefully

The tool registry (tools/registry.py) converts these functions
into OpenAI function-calling schemas automatically.
"""

import logging
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)


class SlackTools:
    """
    Slack API operations exposed as agent tools.

    The Slack client and memory manager are injected via the constructor,
    keeping this class testable and decoupled from global state.
    """

    def __init__(self, slack_client=None, memory_manager=None):
        self.slack_client = slack_client
        self.memory = memory_manager

    async def fetch_channel_messages(
        self,
        channel_id: str,
        hours: int = 24,
        limit: int = 100,
    ) -> str:
        """
        Fetch recent messages from a Slack channel.

        Args:
            channel_id: The Slack channel ID (e.g., C01234ABCDE).
            hours: How many hours back to look (default: 24).
            limit: Maximum number of messages to return.

        Returns:
            A formatted string of messages with timestamps and authors.
        """
        if not self.slack_client:
            return "❌ Slack client not available."

        try:
            # Calculate the "oldest" timestamp for the API
            oldest = datetime.now(timezone.utc) - timedelta(hours=hours)
            oldest_ts = str(oldest.timestamp())

            result = await self.slack_client.conversations_history(
                channel=channel_id,
                oldest=oldest_ts,
                limit=limit,
            )
            messages = result.get("messages", [])

            if not messages:
                return f"No messages found in the last {hours} hours."

            # Format messages (newest first → reverse for chronological)
            lines = []
            for msg in reversed(messages):
                user = msg.get("user", "unknown")
                text = msg.get("text", "")
                ts = msg.get("ts", "")
                try:
                    dt = datetime.fromtimestamp(float(ts), tz=timezone.utc)
                    time_str = dt.strftime("%H:%M")
                except (ValueError, OSError):
                    time_str = "??:??"
                lines.append(f"[{time_str}] <@{user}>: {text}")

            return "\n".join(lines)

        except Exception as e:
            logger.error(f"Failed to fetch messages: {e}")
            return f"❌ Error fetching messages: {e}"

    async def post_message(self, channel_id: str, text: str) -> str:
        """
        Post a message to a Slack channel.

        Args:
            channel_id: The target channel ID.
            text: The message text (Slack markdown supported).

        Returns:
            Confirmation with the message timestamp.
        """
        if not self.slack_client:
            return "❌ Slack client not available."

        try:
            result = await self.slack_client.chat_postMessage(
                channel=channel_id,
                text=text,
            )
            ts = result.get("ts", "")
            return f"✅ Message posted (ts: {ts})"
        except Exception as e:
            logger.error(f"Failed to post message: {e}")
            return f"❌ Error posting message: {e}"

    async def schedule_reminder(
        self,
        channel_id: str,
        message: str,
        minutes_from_now: int = 5,
    ) -> str:
        """
        Schedule a reminder to be sent after a delay.

        The reminder is stored in the heartbeat state and delivered
        by the heartbeat runner when it's due.

        Args:
            channel_id: Where to send the reminder (channel or DM ID).
            message: The reminder message text.
            minutes_from_now: How many minutes until the reminder fires.

        Returns:
            Confirmation of the scheduled reminder.
        """
        if not self.memory:
            return "❌ Memory manager not available."

        due_at = datetime.now(timezone.utc) + timedelta(minutes=minutes_from_now)

        await self.memory.add_reminder({
            "channel": channel_id,
            "message": message,
            "due_at": due_at.isoformat(),
        })

        return (
            f"✅ Reminder scheduled for {minutes_from_now} minutes from now "
            f"({due_at.strftime('%H:%M UTC')})"
        )

    async def schedule_channel_message(
        self,
        channel_id: str,
        text: str,
        hour: int = 10,
        minute: int = 0,
        recurrence: str = "daily",
    ) -> str:
        """
        Schedule a recurring message to be posted at a specific time.

        Args:
            channel_id: The target channel ID.
            text: The message text.
            hour: Hour of day (UTC, 0-23) to post.
            minute: Minute of hour to post.
            recurrence: "daily" for recurring, "once" for one-time.

        Returns:
            Confirmation of the scheduled message.
        """
        if not self.memory:
            return "❌ Memory manager not available."

        # Calculate the next occurrence
        now = datetime.now(timezone.utc)
        post_at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if post_at <= now:
            post_at += timedelta(days=1)

        await self.memory.add_scheduled_message({
            "channel": channel_id,
            "text": text,
            "post_at": post_at.isoformat(),
            "recurrence": recurrence,
        })

        time_str = post_at.strftime("%Y-%m-%d %H:%M UTC")
        return f"✅ Message scheduled for {time_str} ({recurrence})"

    async def list_channels(self) -> str:
        """
        List all channels the bot is a member of.

        Returns:
            A formatted list of channels with IDs and names.
        """
        if not self.slack_client:
            return "❌ Slack client not available."

        try:
            result = await self.slack_client.conversations_list(
                types="public_channel,private_channel",
            )
            channels = [
                ch for ch in result.get("channels", [])
                if ch.get("is_member")
            ]

            if not channels:
                return "The bot is not a member of any channels."

            lines = []
            for ch in channels:
                lines.append(f"• #{ch['name']} (ID: {ch['id']})")

            return "\n".join(lines)
        except Exception as e:
            logger.error(f"Failed to list channels: {e}")
            return f"❌ Error listing channels: {e}"

    async def save_to_memory(
        self,
        entry: str,
        section: str = "Important Facts",
    ) -> str:
        """
        Save a fact or decision to the agent's long-term memory.

        Args:
            entry: The text to remember.
            section: Which MEMORY.md section to file it under.

        Returns:
            Confirmation message.
        """
        if not self.memory:
            return "❌ Memory manager not available."

        await self.memory.append_memory(entry, section)
        return f"✅ Saved to memory [{section}]: {entry[:80]}"
