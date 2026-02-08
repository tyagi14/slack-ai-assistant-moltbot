"""
rag/ — Retrieval-Augmented Generation (RAG) Knowledge Base.

The RAG system gives the agent access to Slack channel history
without stuffing the entire history into the context window.

  • indexer.py   → Fetches messages from Slack channels, chunks them,
                   computes embeddings, and stores them in ChromaDB.
  • retriever.py → Takes a natural-language query, finds the most
                   semantically similar chunks, and returns them as context.

The indexer runs on a schedule (see scheduler/jobs.py).
The retriever is called on-demand by agent/context.py.
"""
