"""
rag/indexer.py — Indexes Slack channel messages into a ChromaDB vector store.

How it works:
  1. Fetches the last N messages from each channel the bot is in.
  2. Groups messages into chunks (by time window or message count).
  3. Computes embeddings using OpenAI's embedding model.
  4. Upserts the chunks into ChromaDB with metadata (channel, timestamp).

The indexer is designed to be idempotent — running it twice with the
same messages won't create duplicates (we use message timestamps as
unique IDs).

This runs on a schedule (see scheduler/jobs.py) and can also be
triggered manually by the agent when a user asks about a channel
that hasn't been indexed recently.

Architecture note:
  ChromaDB handles both storage and similarity search. We use its
  built-in embedding function support, but we also support providing
  our own OpenAI embeddings for consistency with the retriever.
"""

import logging
from datetime import datetime, timezone

import chromadb
from openai import AsyncOpenAI

from config import settings

logger = logging.getLogger(__name__)


class SlackIndexer:
    """
    Fetches Slack messages and indexes them into ChromaDB.

    The Slack client and OpenAI client are injected for testability.
    """

    def __init__(self, slack_client=None, openai_client: AsyncOpenAI | None = None):
        self.slack_client = slack_client
        self.openai_client = openai_client or AsyncOpenAI(api_key=settings.OPENAI_API_KEY)

        # ── Initialize ChromaDB ───────────────────────────
        # PersistentClient stores data on disk so it survives restarts.
        self.chroma = chromadb.PersistentClient(path=settings.RAG_CHROMA_PATH)

        # One collection for all Slack messages.
        # ChromaDB collections are like tables — they hold documents
        # with embeddings and metadata.
        self.collection = self.chroma.get_or_create_collection(
            name="slack_messages",
            metadata={"description": "Indexed Slack channel messages"},
        )

    async def index_channel(self, channel_id: str, channel_name: str = "") -> int:
        """
        Index the most recent messages from a single Slack channel.

        Args:
            channel_id: The Slack channel ID (e.g., C01234ABCDE).
            channel_name: Human-readable channel name (for metadata).

        Returns:
            Number of new chunks indexed.
        """
        if not self.slack_client:
            logger.warning("No Slack client — cannot index channel")
            return 0

        # ── Fetch messages from Slack ─────────────────────
        # conversations.history returns messages newest-first.
        # We fetch up to RAG_MESSAGES_PER_CHANNEL messages.
        try:
            result = await self.slack_client.conversations_history(
                channel=channel_id,
                limit=settings.RAG_MESSAGES_PER_CHANNEL,
            )
            messages = result.get("messages", [])
        except Exception as e:
            logger.error(f"Failed to fetch messages from {channel_id}: {e}")
            return 0

        if not messages:
            logger.info(f"No messages found in {channel_name or channel_id}")
            return 0

        # ── Chunk messages ────────────────────────────────
        # We group messages into chunks of ~10 messages each.
        # Each chunk becomes one document in the vector store.
        # This balances granularity (not too broad) with context
        # (not too narrow — a single message often lacks context).
        chunks = self._chunk_messages(messages, chunk_size=10)

        # ── Compute embeddings and upsert ─────────────────
        new_count = 0
        for chunk in chunks:
            chunk_id = f"{channel_id}:{chunk['start_ts']}"
            chunk_text = chunk["text"]

            # Skip if already indexed (idempotent)
            existing = self.collection.get(ids=[chunk_id])
            if existing and existing["ids"]:
                continue

            # Compute embedding
            embedding = await self._embed(chunk_text)

            # Store in ChromaDB
            self.collection.add(
                ids=[chunk_id],
                documents=[chunk_text],
                embeddings=[embedding],
                metadatas=[{
                    "channel_id": channel_id,
                    "channel_name": channel_name,
                    "start_ts": chunk["start_ts"],
                    "end_ts": chunk["end_ts"],
                    "message_count": chunk["message_count"],
                    "indexed_at": datetime.now(timezone.utc).isoformat(),
                }],
            )
            new_count += 1

        logger.info(
            f"Indexed {new_count} new chunks from #{channel_name or channel_id} "
            f"({len(messages)} messages total)"
        )
        return new_count

    async def index_all_channels(self) -> dict[str, int]:
        """
        Index all channels the bot is a member of.

        Returns a dict mapping channel names to the number of new
        chunks indexed.
        """
        if not self.slack_client:
            logger.warning("No Slack client — cannot index channels")
            return {}

        # Get list of channels the bot is in
        try:
            result = await self.slack_client.conversations_list(
                types="public_channel,private_channel",
            )
            channels = [
                ch for ch in result.get("channels", [])
                if ch.get("is_member")
            ]
        except Exception as e:
            logger.error(f"Failed to list channels: {e}")
            return {}

        results = {}
        for ch in channels:
            count = await self.index_channel(
                channel_id=ch["id"],
                channel_name=ch.get("name", ""),
            )
            results[ch.get("name", ch["id"])] = count

        return results

    # ──────────────────────────────────────────────────────
    # Private helpers
    # ──────────────────────────────────────────────────────

    def _chunk_messages(
        self, messages: list[dict], chunk_size: int = 10
    ) -> list[dict]:
        """
        Group messages into chunks for indexing.

        Each chunk is a dict with:
          - text: The concatenated message texts
          - start_ts: Timestamp of the first message in the chunk
          - end_ts: Timestamp of the last message in the chunk
          - message_count: Number of messages in the chunk

        Messages from Slack are newest-first, so we reverse them
        to get chronological order within each chunk.
        """
        # Reverse to chronological order
        messages = list(reversed(messages))

        chunks = []
        for i in range(0, len(messages), chunk_size):
            batch = messages[i : i + chunk_size]

            # Build a readable text block from the messages
            lines = []
            for msg in batch:
                user = msg.get("user", "unknown")
                text = msg.get("text", "")
                ts = msg.get("ts", "")
                # Convert Unix timestamp to readable time
                try:
                    dt = datetime.fromtimestamp(float(ts), tz=timezone.utc)
                    time_str = dt.strftime("%Y-%m-%d %H:%M")
                except (ValueError, OSError):
                    time_str = ts
                lines.append(f"[{time_str}] <@{user}>: {text}")

            chunks.append({
                "text": "\n".join(lines),
                "start_ts": batch[0].get("ts", ""),
                "end_ts": batch[-1].get("ts", ""),
                "message_count": len(batch),
            })

        return chunks

    async def _embed(self, text: str) -> list[float]:
        """
        Compute an embedding vector for the given text.

        Uses OpenAI's embedding API. The model is configured in .env
        (default: text-embedding-3-small).
        """
        response = await self.openai_client.embeddings.create(
            model=settings.OPENAI_EMBEDDING_MODEL,
            input=text,
        )
        return response.data[0].embedding
