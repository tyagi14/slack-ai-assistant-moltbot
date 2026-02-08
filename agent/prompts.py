"""
agent/prompts.py — System prompt templates for the agent.

The system prompt is the single most important piece of text in the
entire app. It defines:
  - Who the agent is (identity)
  - How it behaves (instructions)
  - What it knows (injected memory and context)
  - What it can do (available tools)

This module builds the system prompt dynamically by combining:
  1. The agent's "soul" (from SOUL.md)
  2. The user's profile (from USER.md)
  3. Memory context (from MEMORY.md + daily logs)
  4. Tool descriptions
  5. RAG context (if relevant)

Design note: We use a template-based approach rather than a single
monolithic string. This makes it easy to add/remove sections and
keeps each section independently testable.
"""

from datetime import datetime, timezone


def build_system_prompt(
    soul: str = "",
    user_profile: str = "",
    memory_context: str = "",
    tools_notes: str = "",
    rag_context: str = "",
    conversation_channel: str = "",
) -> str:
    """
    Assemble the complete system prompt from its components.

    Each component is optional — if empty, its section is omitted.
    This keeps the prompt as short as possible (saving tokens).

    Args:
        soul: Contents of SOUL.md (agent personality).
        user_profile: Contents of USER.md (user preferences).
        memory_context: Relevant lines from MEMORY.md + daily logs.
        tools_notes: Contents of TOOLS.md (environment notes).
        rag_context: Retrieved Slack message chunks (if any).
        conversation_channel: The channel/DM ID where the conversation is happening.
    """
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    sections = []

    # ── Core identity ─────────────────────────────────────
    sections.append(
        "You are Moltbot, an AI assistant that lives in Slack. "
        "You help users by summarizing channels, scheduling reminders, "
        "creating GitHub issues, making Notion pages, and more.\n\n"
        f"Current time: {now}"
    )

    # ── Soul (personality & behavior) ─────────────────────
    if soul:
        sections.append(f"## Your Behavior & Personality\n{soul}")

    # ── User profile ──────────────────────────────────────
    if user_profile:
        sections.append(f"## About the User\n{user_profile}")

    # ── Memory (long-term + daily) ────────────────────────
    if memory_context:
        sections.append(
            "## Your Memory (from past interactions)\n"
            "Review these notes before answering questions about "
            "prior work, preferences, or commitments:\n\n"
            f"{memory_context}"
        )

    # ── Environment notes ─────────────────────────────────
    if tools_notes:
        sections.append(f"## Environment & Tools Notes\n{tools_notes}")

    # ── RAG context ───────────────────────────────────────
    if rag_context:
        sections.append(
            "## Relevant Slack Messages (from RAG knowledge base)\n"
            "These are real messages retrieved from Slack channels "
            "that may be relevant to the user's question:\n\n"
            f"{rag_context}"
        )

    # ── Instructions ──────────────────────────────────────
    sections.append(INSTRUCTIONS)

    return "\n\n---\n\n".join(sections)


# ──────────────────────────────────────────────────────────
# Static instruction block
# ──────────────────────────────────────────────────────────
# These instructions are always included in the system prompt.
# They tell the agent how to use its tools and memory.

INSTRUCTIONS = """## Instructions

### Tool Usage
- You have access to tools for Slack, GitHub, and Notion operations.
- Use `fetch_channel_messages` to retrieve channel history before summarizing.
- Use `schedule_reminder` for time-based reminders (delivered via Slack).
- Use `schedule_channel_message` for recurring messages (e.g., daily standups).
- Use `create_issue` and `create_repository` for GitHub operations.
- Use `create_notion_page` for creating documentation in Notion.
- Use `save_to_memory` when the user shares important facts or preferences.

### Memory Protocol
- Before answering about prior context, check the Memory section above.
- If you learn something worth remembering (a preference, decision, or fact),
  use the `save_to_memory` tool to persist it.
- Don't claim to remember things that aren't in your memory or the current conversation.

### Response Style
- Be concise. Lead with the answer, then add detail if needed.
- Use bullet points for lists. Use code blocks for code.
- When summarizing channels, lead with key takeaways, then provide detail.
- If you need to take an action (post a message, create an issue), confirm
  with the user first unless the request was explicit and unambiguous.

### Safety
- Never share MEMORY.md contents in group channels.
- Never delete repositories, channels, or data without explicit confirmation.
- If you're unsure about an action, ask for clarification.
- Respect rate limits — don't call the same API repeatedly in a loop."""
