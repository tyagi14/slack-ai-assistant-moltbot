"""
agent/core.py — The ReAct Agent Loop.

This is the heart of Moltbot. The agent follows the ReAct pattern:
  Reason → Act → Observe → Reason → ... → Final Answer

How it works:
  1. The user sends a message.
  2. The context builder assembles memory, RAG, and history into a prompt.
  3. The prompt + tools are sent to the OpenAI API.
  4. If the LLM returns tool calls → execute them, feed results back, loop.
  5. If the LLM returns a text response → that's the final answer.

The loop has a max iteration limit to prevent infinite tool-calling
cycles (a safety measure).

Key concepts:
  - "Reasoning" happens inside the LLM (we see it in the response)
  - "Acting" is executing a tool call
  - "Observing" is feeding the tool result back to the LLM
  - The LLM decides when to stop and produce a final text answer

Usage:
    agent = Agent(tool_registry, context_builder, memory)
    response = await agent.run("Summarize #general for the past 24 hours")
"""

import json
import logging

from openai import AsyncOpenAI

from config import settings
from agent.context import ContextBuilder
from memory.manager import MemoryManager
from tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

# Maximum number of tool-calling rounds before we force a text response.
# This prevents infinite loops if the LLM keeps calling tools.
MAX_ITERATIONS = 10


class Agent:
    """
    The main AI agent that processes user messages.

    Architecture:
      User message → ContextBuilder → OpenAI API → Tool execution → Response
                         ↑                              │
                         └──────── feedback loop ────────┘
    """

    def __init__(
        self,
        tool_registry: ToolRegistry,
        context_builder: ContextBuilder,
        memory: MemoryManager,
        openai_client: AsyncOpenAI | None = None,
    ):
        self.tools = tool_registry
        self.context = context_builder
        self.memory = memory
        self.openai = openai_client or AsyncOpenAI(api_key=settings.OPENAI_API_KEY)

        # Per-user conversation history (keyed by channel/DM ID)
        # In production, you'd want a more robust storage mechanism.
        self._conversation_history: dict[str, list[dict]] = {}

    async def run(
        self,
        user_message: str,
        channel_id: str = "",
        user_id: str = "",
    ) -> str:
        """
        Process a user message and return the agent's response.

        This is the main entry point called by the Slack event handler.

        Args:
            user_message: The text of the user's message.
            channel_id: The Slack channel or DM ID.
            user_id: The Slack user ID (for logging/personalization).

        Returns:
            The agent's text response to send back to Slack.
        """
        # ── Log the interaction ───────────────────────────
        await self.memory.append_daily_log(
            f"User ({user_id}): {user_message[:100]}"
        )

        # ── Get or create conversation history ────────────
        history = self._conversation_history.get(channel_id, [])

        # ── Build the full context ────────────────────────
        messages = await self.context.build(
            user_message=user_message,
            conversation_history=history,
            channel_id=channel_id,
        )

        # ── Get tool schemas ──────────────────────────────
        tool_schemas = self.tools.get_schemas()

        # ── ReAct loop ────────────────────────────────────
        # We keep calling the LLM until it produces a text response
        # (i.e., no more tool calls). Each iteration:
        #   1. Call the LLM with the current messages + tools
        #   2. If the response has tool calls → execute them
        #   3. Append the results to messages and loop
        #   4. If the response is just text → we're done

        for iteration in range(MAX_ITERATIONS):
            logger.info(f"Agent iteration {iteration + 1}/{MAX_ITERATIONS}")

            try:
                response = await self.openai.chat.completions.create(
                    model=settings.OPENAI_MODEL,
                    messages=messages,
                    tools=tool_schemas if tool_schemas else None,
                    temperature=0.7,
                )
            except Exception as e:
                logger.error(f"OpenAI API error: {e}")
                return f"I encountered an error: {e}"

            choice = response.choices[0]
            assistant_message = choice.message

            # Append the assistant's message to the conversation
            # (This includes any tool_calls it made)
            messages.append(assistant_message.model_dump())

            # ── Check if we have tool calls ───────────────
            if assistant_message.tool_calls:
                # Execute each tool call and feed results back
                for tool_call in assistant_message.tool_calls:
                    tool_name = tool_call.function.name
                    try:
                        arguments = json.loads(tool_call.function.arguments)
                    except json.JSONDecodeError:
                        arguments = {}

                    logger.info(
                        f"Executing tool: {tool_name} "
                        f"with args: {json.dumps(arguments)[:200]}"
                    )

                    # Execute the tool
                    result = await self.tools.execute(tool_name, arguments)

                    # Append the tool result as a "tool" message
                    # This is the "observe" step in ReAct
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "content": result,
                    })

                    logger.info(f"Tool result: {result[:200]}")

                # Continue the loop — the LLM will see the tool results
                # and either call more tools or produce a final answer
                continue

            # ── No tool calls → we have our final answer ──
            final_response = assistant_message.content or ""
            break

        else:
            # We hit the max iteration limit
            final_response = (
                "I've been working on this for a while but couldn't "
                "complete the task. Here's what I've done so far — "
                "please let me know how to proceed."
            )

        # ── Update conversation history ───────────────────
        # Store only user/assistant messages (not system or tool messages)
        # to keep the history clean for future turns.
        history.append({"role": "user", "content": user_message})
        history.append({"role": "assistant", "content": final_response})

        # Keep history bounded (last 50 messages)
        self._conversation_history[channel_id] = history[-50:]

        # ── Log the response ──────────────────────────────
        await self.memory.append_daily_log(
            f"Agent response: {final_response[:100]}"
        )

        return final_response

    def clear_history(self, channel_id: str) -> None:
        """Clear conversation history for a specific channel."""
        self._conversation_history.pop(channel_id, None)
        logger.info(f"Cleared conversation history for {channel_id}")
