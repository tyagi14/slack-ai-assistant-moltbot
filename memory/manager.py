"""
memory/manager.py — Read/write orchestrator for all memory layers.

The memory system has several persistent files on disk:
  • MEMORY.md         → Curated long-term facts (decisions, preferences)
  • USER.md           → User identity and communication preferences
  • SOUL.md           → Agent personality/behavior definition
  • TOOLS.md          → Environment-specific notes
  • heartbeat_state.json → Lightweight scheduler/reminder state
  • daily/YYYY-MM-DD.md  → Raw daily logs

This module provides a clean async API so the rest of the codebase
never touches file I/O directly. Every read returns a string (or dict
for JSON). Every write is append-friendly for logs, or full-replace
for structured files.

Usage:
    from memory.manager import MemoryManager
    mm = MemoryManager()
    soul = await mm.read_soul()
    await mm.append_daily_log("User asked about project deadlines")
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import settings

logger = logging.getLogger(__name__)


class MemoryManager:
    """
    Unified interface to the file-backed memory store.

    Design choice: We use plain files (Markdown + JSON) instead of a
    database because they're human-readable, version-controllable, and
    trivially inspectable — perfect for an educational project.
    """

    def __init__(self, store_dir: Path | None = None):
        self.store_dir = store_dir or settings.MEMORY_STORE_DIR
        self.daily_dir = self.store_dir / "daily"
        # Ensure directories exist (idempotent)
        self.daily_dir.mkdir(parents=True, exist_ok=True)

    # ──────────────────────────────────────────────────────
    # Markdown file readers
    # ──────────────────────────────────────────────────────

    async def read_memory(self) -> str:
        """Read the curated long-term memory (MEMORY.md)."""
        return self._read_file("MEMORY.md")

    async def read_user(self) -> str:
        """Read user preferences (USER.md)."""
        return self._read_file("USER.md")

    async def read_soul(self) -> str:
        """Read agent personality definition (SOUL.md)."""
        return self._read_file("SOUL.md")

    async def read_tools(self) -> str:
        """Read environment/tools notes (TOOLS.md)."""
        return self._read_file("TOOLS.md")

    async def read_daily_log(self, date: str | None = None) -> str:
        """
        Read a daily log file.

        Args:
            date: ISO date string (YYYY-MM-DD). Defaults to today.
        """
        date = date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        path = self.daily_dir / f"{date}.md"
        if not path.exists():
            return ""
        return path.read_text(encoding="utf-8")

    async def search_memory_files(self, query: str) -> list[dict[str, str]]:
        """
        Simple keyword search across all memory files.

        This is the "mandatory recall step" — before the agent answers
        questions about prior work, preferences, or TODOs, it searches
        memory files for relevant lines.

        Returns a list of {"file": filename, "line": matching_line} dicts.
        """
        query_lower = query.lower()
        results: list[dict[str, str]] = []

        # Search curated memory
        for filename in ["MEMORY.md", "USER.md", "TOOLS.md"]:
            content = self._read_file(filename)
            for line in content.splitlines():
                if query_lower in line.lower() and line.strip():
                    results.append({"file": filename, "line": line.strip()})

        # Search recent daily logs (last 7 days)
        for log_file in sorted(self.daily_dir.glob("*.md"), reverse=True)[:7]:
            content = log_file.read_text(encoding="utf-8")
            for line in content.splitlines():
                if query_lower in line.lower() and line.strip():
                    results.append({
                        "file": f"daily/{log_file.name}",
                        "line": line.strip(),
                    })

        return results

    # ──────────────────────────────────────────────────────
    # Writers
    # ──────────────────────────────────────────────────────

    async def append_memory(self, entry: str, section: str = "Important Facts") -> None:
        """
        Append a line to MEMORY.md under the given section heading.

        The agent calls this when it identifies a fact worth persisting
        (a decision, commitment, or recurring preference).
        """
        path = self.store_dir / "MEMORY.md"
        content = path.read_text(encoding="utf-8")

        # Find the section and append after it
        section_header = f"## {section}"
        if section_header in content:
            # Insert the new entry right after the section heading
            parts = content.split(section_header, 1)
            timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            new_entry = f"\n- {timestamp} — {entry}"
            content = parts[0] + section_header + new_entry + parts[1]
        else:
            # Section doesn't exist — append at the end
            timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            content += f"\n\n## {section}\n- {timestamp} — {entry}\n"

        path.write_text(content, encoding="utf-8")
        logger.info(f"Appended to MEMORY.md [{section}]: {entry[:80]}")

    async def append_daily_log(self, entry: str) -> None:
        """
        Append a timestamped entry to today's daily log.

        Daily logs capture raw events, scratch notes, and running
        observations. They are later distilled into MEMORY.md.
        """
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        path = self.daily_dir / f"{today}.md"

        # Create the file with a header if it doesn't exist
        if not path.exists():
            path.write_text(
                f"# Daily Log — {today}\n\n",
                encoding="utf-8",
            )

        timestamp = datetime.now(timezone.utc).strftime("%H:%M:%S")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"- [{timestamp}] {entry}\n")

        logger.debug(f"Daily log [{today}]: {entry[:80]}")

    async def update_user(self, field: str, value: str) -> None:
        """
        Update a specific field in USER.md.

        Args:
            field: The field label (e.g., "Name", "Timezone")
            value: The new value
        """
        path = self.store_dir / "USER.md"
        content = path.read_text(encoding="utf-8")

        # Look for "- **Field:**" pattern and replace the value
        import re
        pattern = rf"(- \*\*{re.escape(field)}:\*\*)\s*(.*)"
        replacement = rf"\1 {value}"
        new_content, count = re.subn(pattern, replacement, content)

        if count > 0:
            path.write_text(new_content, encoding="utf-8")
            logger.info(f"Updated USER.md: {field} = {value}")
        else:
            logger.warning(f"Field '{field}' not found in USER.md")

    # ──────────────────────────────────────────────────────
    # Heartbeat state (JSON)
    # ──────────────────────────────────────────────────────

    async def read_heartbeat_state(self) -> dict[str, Any]:
        """Read the heartbeat state file."""
        path = self.store_dir / "heartbeat_state.json"
        if not path.exists():
            return {
                "last_heartbeat": None,
                "last_index_run": None,
                "pending_reminders": [],
                "scheduled_messages": [],
            }
        return json.loads(path.read_text(encoding="utf-8"))

    async def write_heartbeat_state(self, state: dict[str, Any]) -> None:
        """Write the heartbeat state file (full replace)."""
        path = self.store_dir / "heartbeat_state.json"
        path.write_text(
            json.dumps(state, indent=2, default=str),
            encoding="utf-8",
        )

    async def add_reminder(self, reminder: dict[str, str]) -> None:
        """
        Add a reminder to the heartbeat state.

        Args:
            reminder: Dict with keys "message", "due_at" (ISO timestamp),
                      and optionally "channel" (defaults to DM).
        """
        state = await self.read_heartbeat_state()
        state["pending_reminders"].append(reminder)
        await self.write_heartbeat_state(state)
        logger.info(f"Reminder scheduled: {reminder['message'][:60]}")

    async def add_scheduled_message(self, msg: dict[str, str]) -> None:
        """
        Add a scheduled message to the heartbeat state.

        Args:
            msg: Dict with keys "channel", "text", "post_at" (ISO timestamp),
                 and optionally "recurrence" (e.g., "daily").
        """
        state = await self.read_heartbeat_state()
        state["scheduled_messages"].append(msg)
        await self.write_heartbeat_state(state)
        logger.info(f"Scheduled message for {msg.get('channel')}: {msg['text'][:60]}")

    # ──────────────────────────────────────────────────────
    # Private helpers
    # ──────────────────────────────────────────────────────

    def _read_file(self, filename: str) -> str:
        """Read a file from the memory store directory."""
        path = self.store_dir / filename
        if not path.exists():
            logger.warning(f"Memory file not found: {path}")
            return ""
        return path.read_text(encoding="utf-8")
