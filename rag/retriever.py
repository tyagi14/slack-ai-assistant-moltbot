"""
rag/retriever.py — Semantic search over the indexed Slack message store.

This is the "read" side of the RAG pipeline:
  1. Takes a natural-language query from the agent.
  2. Computes an embedding for the query.
  3. Finds the most similar document chunks in ChromaDB.
  4. Returns the top-K results with metadata.

The agent (via agent/context.py) decides when to call the retriever.
Typical triggers:
  - User asks "what was discussed in #general yesterday?"
  - User asks to summarize a channel
  - User asks about a specific topic across channels

Usage:
    from rag.retriever import SlackRetriever
    retriever = SlackRetriever()
    results = await retriever.search("deployment issues", top_k=5)
"""

import logging

import chromadb
from openai import AsyncOpenAI

from config import settings

logger = logging.getLogger(__name__)


class SlackRetriever:
    """
    Queries the ChromaDB vector store for relevant Slack message chunks.
    """

    def __init__(self, openai_client: AsyncOpenAI | None = None):
        self.openai_client = openai_client or AsyncOpenAI(api_key=settings.OPENAI_API_KEY)

        # Connect to the same persistent ChromaDB instance as the indexer
        self.chroma = chromadb.PersistentClient(path=settings.RAG_CHROMA_PATH)
        self.collection = self.chroma.get_or_create_collection(
            name="slack_messages",
        )

    async def search(
        self,
        query: str,
        top_k: int = 5,
        channel_id: str | None = None,
    ) -> list[dict]:
        """
        Search for message chunks relevant to the query.

        Args:
            query: Natural-language search query.
            top_k: Number of results to return (default: 5).
            channel_id: Optional — restrict search to a specific channel.

        Returns:
            A list of result dicts, each containing:
              - text: The chunk text
              - channel_name: Source channel
              - channel_id: Source channel ID
              - start_ts / end_ts: Time range of messages in the chunk
              - distance: Similarity distance (lower = more similar)
        """
        # ── Compute query embedding ───────────────────────
        query_embedding = await self._embed(query)

        # ── Build ChromaDB query ──────────────────────────
        where_filter = None
        if channel_id:
            where_filter = {"channel_id": channel_id}

        try:
            results = self.collection.query(
                query_embeddings=[query_embedding],
                n_results=top_k,
                where=where_filter,
                include=["documents", "metadatas", "distances"],
            )
        except Exception as e:
            logger.error(f"ChromaDB query failed: {e}")
            return []

        # ── Format results ────────────────────────────────
        # ChromaDB returns parallel lists: ids, documents, metadatas, distances
        formatted = []
        if results and results["documents"]:
            for i, doc in enumerate(results["documents"][0]):
                meta = results["metadatas"][0][i] if results["metadatas"] else {}
                dist = results["distances"][0][i] if results["distances"] else None
                formatted.append({
                    "text": doc,
                    "channel_name": meta.get("channel_name", ""),
                    "channel_id": meta.get("channel_id", ""),
                    "start_ts": meta.get("start_ts", ""),
                    "end_ts": meta.get("end_ts", ""),
                    "distance": dist,
                })

        logger.info(
            f"RAG search for '{query[:50]}' returned {len(formatted)} results"
        )
        return formatted

    async def search_channel(
        self,
        channel_id: str,
        query: str,
        top_k: int = 5,
    ) -> list[dict]:
        """
        Convenience method: search within a specific channel.

        This is a thin wrapper around `search()` that pre-fills
        the channel_id filter.
        """
        return await self.search(query=query, top_k=top_k, channel_id=channel_id)


    def get_collection_stats(self) -> dict:
        """
        Return basic stats about the indexed data.

        Useful for diagnostics and for the agent to report
        how much data is available.
        """
        count = self.collection.count()
        return {
            "total_chunks": count,
            "collection_name": "slack_messages",
            "chroma_path": settings.RAG_CHROMA_PATH,
        }

    # ──────────────────────────────────────────────────────
    # Private helpers
    # ──────────────────────────────────────────────────────

    async def _embed(self, text: str) -> list[float]:
        """Compute an embedding vector for the given text."""
        response = await self.openai_client.embeddings.create(
            model=settings.OPENAI_EMBEDDING_MODEL,
            input=text,
        )
        return response.data[0].embedding
