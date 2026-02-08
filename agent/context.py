"""
agent/context.py — Context builder for the agent.

This module decides what goes into the agent's context window.
It assembles:
  1. Memory (SOUL.md, USER.md, MEMORY.md, daily logs)
  2. RAG results (if the query is about channel content)
  3. Conversation history (from the current session)

The key design challenge is fitting everything into a finite
context window. We use a tiered approach:
  - Always include: soul, user profile, recent memory
  - Conditionally include: RAG results (only if query needs them)
  - Truncate if needed: older conversation history first

Context Assembly Pipeline:
  User message
       │
       ▼
  Should we use RAG?  ──yes──▶  Query retriever
       │                              │
       no                             ▼
       │                        RAG results
       ▼                              │
  Load memory files ◀─────────────────┘
       │
       ▼
  Build system prompt
       │
       ▼
  Assemble messages array
       │
       ▼
  Return to agent/core.py
"""

import logging
import re

from memory.manager import MemoryManager
from rag.retriever import SlackRetriever
from agent.prompts import build_system_prompt

logger = logging.getLogger(__name__)


class ContextBuilder:
    """
    Assembles the full context for an agent turn.

    This is the "brain stem" of the agent — it gathers all the
    information the LLM needs to produce a good response.
    """

    def __init__(
        self,
        memory: MemoryManager,
        retriever: SlackRetriever,
    ):
        self.memory = memory
        self.retriever = retriever

    async def build(
        self,
        user_message: str,
        conversation_history: list[dict],
        channel_id: str = "",
    ) -> list[dict]:
        """
        Build the full messages array for the OpenAI API.

        Args:
            user_message: The latest message from the user.
            conversation_history: Prior messages in this conversation.
            channel_id: The channel/DM where the conversation is happening.

        Returns:
            A list of message dicts ready for the OpenAI chat API:
            [{"role": "system", "content": "..."}, {"role": "user", ...}, ...]
        """
        # ── Step 1: Load memory files ─────────────────────
        soul = await self.memory.read_soul()
        user_profile = await self.memory.read_user()
        tools_notes = await self.memory.read_tools()

        # Mandatory recall step: search memory for relevant context
        memory_context = await self._recall_relevant_memory(user_message)

        # ── Step 2: Conditionally query RAG ───────────────
        rag_context = ""
        if self._should_use_rag(user_message):
            rag_context = await self._get_rag_context(user_message, channel_id)

        # ── Step 3: Build the system prompt ───────────────
        system_prompt = build_system_prompt(
            soul=soul,
            user_profile=user_profile,
            memory_context=memory_context,
            tools_notes=tools_notes,
            rag_context=rag_context,
            conversation_channel=channel_id,
        )

        # ── Step 4: Assemble the messages array ───────────
        messages = [{"role": "system", "content": system_prompt}]

        # Add conversation history (keep the most recent turns)
        # We limit to ~20 messages to stay within context limits.
        recent_history = conversation_history[-20:]
        messages.extend(recent_history)

        # Add the current user message
        messages.append({"role": "user", "content": user_message})

        logger.info(
            f"Context built: {len(messages)} messages, "
            f"RAG={'yes' if rag_context else 'no'}, "
            f"memory_lines={memory_context.count(chr(10))}"
        )

        return messages

    def _should_use_rag(self, message: str) -> bool:
        """
        Decide whether to query the RAG knowledge base.

        We use simple heuristics to detect when the user is asking
        about channel content. This avoids unnecessary embedding
        API calls and keeps responses fast for simple questions.

        Triggers RAG:
          - Mentions a channel (#channel-name or channel ID)
          - Asks about "messages", "discussed", "summary", "conversation"
          - Asks about something "yesterday", "today", "last week"

        Does NOT trigger RAG:
          - Simple commands ("set a reminder", "create an issue")
          - Meta questions ("what can you do?", "help")
        """
        message_lower = message.lower()

        # Channel reference patterns
        channel_patterns = [
            r"#[\w-]+",           # #channel-name
            r"<#C[\w]+\|[\w-]+>", # Slack's channel mention format
            r"C[A-Z0-9]{8,}",     # Raw channel ID
        ]
        for pattern in channel_patterns:
            if re.search(pattern, message):
                return True

        # Content-related keywords
        rag_keywords = [
            "summarize", "summary", "discussed", "conversation",
            "messages", "what was said", "catch me up", "what happened",
            "channel history", "recent activity", "scan", "issues in",
        ]
        if any(kw in message_lower for kw in rag_keywords):
            return True

        # Time-related keywords (suggest looking at past messages)
        time_keywords = [
            "yesterday", "today", "last week", "past 24 hours",
            "this morning", "recent", "earlier",
        ]
        if any(kw in message_lower for kw in time_keywords):
            return True

        return False

    async def _get_rag_context(self, message: str, channel_id: str) -> str:
        """
        Query the RAG retriever and format results for the prompt.

        Returns a formatted string of relevant message chunks,
        or empty string if nothing is found.
        """
        try:
            # If the message references a specific channel, search only that one
            specific_channel = self._extract_channel_id(message)

            results = await self.retriever.search(
                query=message,
                top_k=5,
                channel_id=specific_channel or None,
            )

            if not results:
                return ""

            # Format results into a readable block
            formatted = []
            for r in results:
                channel_name = r.get("channel_name", "unknown")
                formatted.append(f"### #{channel_name}\n{r['text']}")

            return "\n\n".join(formatted)

        except Exception as e:
            logger.error(f"RAG retrieval failed: {e}")
            return ""

    async def _recall_relevant_memory(self, message: str) -> str:
        """
        Search memory files for lines relevant to the user's message.

        This implements the "mandatory recall step" — the agent checks
        its memory before claiming ignorance about past context.
        """
        # Extract key words from the message (simple approach)
        # We search for each word that's >3 chars and not a stop word
        stop_words = {
            "the", "and", "for", "that", "this", "with", "from",
            "what", "when", "where", "which", "who", "how", "can",
            "you", "your", "please", "about", "have", "will",
        }
        words = [
            w for w in message.lower().split()
            if len(w) > 3 and w not in stop_words
        ]

        if not words:
            return ""

        # Search for the most distinctive words (up to 3)
        all_results = []
        for word in words[:3]:
            results = await self.memory.search_memory_files(word)
            all_results.extend(results)

        if not all_results:
            return ""

        # Deduplicate and format
        seen = set()
        lines = []
        for r in all_results:
            key = r["line"]
            if key not in seen:
                seen.add(key)
                lines.append(f"[{r['file']}] {r['line']}")

        # Limit to 20 lines to avoid bloating the context
        return "\n".join(lines[:20])

    def _extract_channel_id(self, message: str) -> str | None:
        """
        Try to extract a Slack channel ID from the message.

        Handles formats like:
          - <#C01234ABCDE|general>  (Slack's mention format)
          - C01234ABCDE             (raw channel ID)
        """
        # Slack mention format: <#C...|name>
        match = re.search(r"<#(C[\w]+)\|", message)
        if match:
            return match.group(1)

        # Raw channel ID
        match = re.search(r"\b(C[A-Z0-9]{8,})\b", message)
        if match:
            return match.group(1)

        return None
