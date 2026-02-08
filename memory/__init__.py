"""
memory/ — Multi-layered Memory System.

Layers (from fastest to most persistent):
  1. Short-term    → Conversation context (handled by agent/context.py)
  2. Working       → Ad-hoc notes in the current session
  3. File-backed   → MEMORY.md (curated) + daily/YYYY-MM-DD.md (logs)
  4. Profile files → USER.md, SOUL.md, TOOLS.md

Key files:
  • manager.py   → Reads/writes across all memory layers
  • heartbeat.py → Periodic health checks and reminder triggers
  • store/       → The actual persistent files on disk
"""
