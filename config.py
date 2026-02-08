"""
config.py — Centralized configuration for Moltbot.

All settings are loaded from environment variables (via .env file).
This module is the single source of truth for every configurable value
in the app. Import `settings` from here instead of reading os.environ
directly — this keeps things DRY and makes it easy to validate at startup.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# ──────────────────────────────────────────────────────────
# Load .env file from the project root (moltbot/.env)
# ──────────────────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env")


class Settings:
    """
    Reads environment variables once and exposes them as typed attributes.

    Why a class instead of bare module-level variables?
    → Easier to mock in tests, easier to pass around, and gives us a
      single place to add validation logic later.
    """

    # ── OpenAI ────────────────────────────────────────────
    OPENAI_API_KEY: str = os.environ.get("OPENAI_API_KEY", "")
    OPENAI_MODEL: str = os.environ.get("OPENAI_MODEL", "gpt-4o")
    OPENAI_EMBEDDING_MODEL: str = os.environ.get(
        "OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"
    )

    # ── Slack ─────────────────────────────────────────────
    SLACK_BOT_TOKEN: str = os.environ.get("SLACK_BOT_TOKEN", "")
    SLACK_APP_TOKEN: str = os.environ.get("SLACK_APP_TOKEN", "")

    # ── GitHub ────────────────────────────────────────────
    GITHUB_PERSONAL_ACCESS_TOKEN: str = os.environ.get(
        "GITHUB_PERSONAL_ACCESS_TOKEN", ""
    )

    # ── Notion ────────────────────────────────────────────
    NOTION_API_KEY: str = os.environ.get("NOTION_API_KEY", "")

    # ── RAG ───────────────────────────────────────────────
    RAG_INDEX_FREQUENCY_MINUTES: int = int(
        os.environ.get("RAG_INDEX_FREQUENCY_MINUTES", "30")
    )
    RAG_MESSAGES_PER_CHANNEL: int = int(
        os.environ.get("RAG_MESSAGES_PER_CHANNEL", "200")
    )
    RAG_CHROMA_PATH: str = os.environ.get(
        "RAG_CHROMA_PATH", str(PROJECT_ROOT / "chroma_data")
    )

    # ── Scheduler ─────────────────────────────────────────
    HEARTBEAT_INTERVAL_MINUTES: int = int(
        os.environ.get("HEARTBEAT_INTERVAL_MINUTES", "5")
    )

    # ── Paths (derived, not from env) ─────────────────────
    MEMORY_STORE_DIR: Path = PROJECT_ROOT / "memory" / "store"
    MEMORY_DAILY_DIR: Path = PROJECT_ROOT / "memory" / "store" / "daily"

    def validate(self) -> list[str]:
        """
        Returns a list of missing-but-required config keys.
        Call this at startup to fail fast with a helpful message.
        """
        errors = []
        if not self.OPENAI_API_KEY:
            errors.append("OPENAI_API_KEY is not set")
        if not self.SLACK_BOT_TOKEN:
            errors.append("SLACK_BOT_TOKEN is not set")
        if not self.SLACK_APP_TOKEN:
            errors.append("SLACK_APP_TOKEN is not set")
        return errors


# ──────────────────────────────────────────────────────────
# Singleton instance — import this everywhere:
#   from config import settings
# ──────────────────────────────────────────────────────────
settings = Settings()
