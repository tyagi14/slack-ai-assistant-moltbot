"""
slack_app/handlers.py — Slack event and message handlers.

This module registers all Slack event handlers using the Bolt
framework's AsyncApp. It's the entry point for all user interactions.

Supported events:
  • DM messages   → Processed by the agent (any message in a DM)
  • @mentions     → Processed by the agent (when mentioned in a channel)
  • /moltbot cmd  → Slash command for quick actions

The handler's job is minimal:
  1. Receive the event from Slack.
  2. Pass the message text to the agent.
  3. Send the agent's response back to Slack.

All intelligence lives in agent/core.py — handlers are just plumbing.
"""

import logging
import re

from slack_bolt.async_app import AsyncApp

from agent.core import Agent

logger = logging.getLogger(__name__)


def register_handlers(app: AsyncApp, agent: Agent) -> None:
    """
    Register all Slack event handlers on the given app.

    This function is called once during startup (from main.py).
    We use a function instead of decorating at module level so
    that we can inject the agent dependency.

    Args:
        app: The Slack Bolt AsyncApp instance.
        agent: The initialized Agent instance.
    """

    # ──────────────────────────────────────────────────────
    # Direct Messages (DMs)
    # ──────────────────────────────────────────────────────
    # When a user sends a DM to the bot, process it through the agent.
    # The `message` event fires for all messages; we filter for DMs
    # by checking `channel_type == "im"`.

    @app.event("message")
    async def handle_message(event, say, client):
        """
        Handle incoming messages.

        This fires for ALL message events (DMs, channels, etc.).
        We only process:
          - DMs (channel_type == "im")
          - Messages that aren't from bots (to avoid infinite loops)
        """
        # Ignore bot messages (prevents infinite loops)
        if event.get("bot_id") or event.get("subtype") == "bot_message":
            return

        channel_type = event.get("channel_type", "")
        channel_id = event.get("channel", "")
        user_id = event.get("user", "")
        text = event.get("text", "")

        if not text.strip():
            return

        # Only process DMs automatically
        # (Channel messages require an @mention — see below)
        if channel_type != "im":
            return

        logger.info(f"DM from {user_id}: {text[:80]}")

        # Show a "typing" indicator while the agent thinks
        # (This is a Slack convention — users expect to see it)
        try:
            await client.reactions_add(
                channel=channel_id,
                timestamp=event.get("ts", ""),
                name="thinking_face",
            )
        except Exception:
            pass  # Non-critical — don't fail on reaction errors

        # ── Run the agent ─────────────────────────────────
        try:
            response = await agent.run(
                user_message=text,
                channel_id=channel_id,
                user_id=user_id,
            )
            await say(response)
        except Exception as e:
            logger.error(f"Agent error: {e}")
            await say(f"Sorry, I hit an error: {e}")

        # Remove the thinking reaction
        try:
            await client.reactions_remove(
                channel=channel_id,
                timestamp=event.get("ts", ""),
                name="thinking_face",
            )
        except Exception:
            pass

    # ──────────────────────────────────────────────────────
    # @mentions in channels
    # ──────────────────────────────────────────────────────
    # When someone @mentions the bot in a channel, process
    # the message through the agent.

    @app.event("app_mention")
    async def handle_mention(event, say, client):
        """
        Handle @moltbot mentions in channels.

        The mention text includes the bot's user ID (e.g., "<@U123> summarize").
        We strip it out before passing to the agent.
        """
        channel_id = event.get("channel", "")
        user_id = event.get("user", "")
        text = event.get("text", "")

        # Strip the bot mention from the text
        # Slack formats mentions as <@U01234ABCDE>
        text = re.sub(r"<@[\w]+>", "", text).strip()

        if not text:
            await say("Hey! How can I help? Just tell me what you need.")
            return

        logger.info(f"Mention from {user_id} in {channel_id}: {text[:80]}")

        # Show thinking indicator
        try:
            await client.reactions_add(
                channel=channel_id,
                timestamp=event.get("ts", ""),
                name="thinking_face",
            )
        except Exception:
            pass

        # Run the agent
        try:
            response = await agent.run(
                user_message=text,
                channel_id=channel_id,
                user_id=user_id,
            )
            await say(response)
        except Exception as e:
            logger.error(f"Agent error on mention: {e}")
            await say(f"Sorry, I hit an error: {e}")

        # Remove thinking reaction
        try:
            await client.reactions_remove(
                channel=channel_id,
                timestamp=event.get("ts", ""),
                name="thinking_face",
            )
        except Exception:
            pass

    # ──────────────────────────────────────────────────────
    # Slash command: /moltbot
    # ──────────────────────────────────────────────────────
    # Optional slash command for quick interactions.
    # Register this command in your Slack app settings.

    @app.command("/moltbot")
    async def handle_slash_command(ack, body, say):
        """
        Handle the /moltbot slash command.

        Usage:
          /moltbot summarize #general
          /moltbot remind me to send an email in 5 minutes
          /moltbot clear history
        """
        await ack()  # Acknowledge the command immediately (Slack requires this)

        text = body.get("text", "").strip()
        channel_id = body.get("channel_id", "")
        user_id = body.get("user_id", "")

        if not text:
            await say(
                "👋 I'm Moltbot! Here's what I can do:\n"
                "• `summarize #channel` — Summarize channel messages\n"
                "• `remind me [message] in [N] minutes` — Set a reminder\n"
                "• `create issue [title] on [repo]` — Create a GitHub issue\n"
                "• `create page [title]` — Create a Notion page\n"
                "• `clear history` — Reset our conversation"
            )
            return

        # Handle "clear history" as a special case
        if text.lower() == "clear history":
            agent.clear_history(channel_id)
            await say("🧹 Conversation history cleared!")
            return

        # Everything else goes through the agent
        logger.info(f"Slash command from {user_id}: {text[:80]}")

        try:
            response = await agent.run(
                user_message=text,
                channel_id=channel_id,
                user_id=user_id,
            )
            await say(response)
        except Exception as e:
            logger.error(f"Agent error on slash command: {e}")
            await say(f"Sorry, I hit an error: {e}")
