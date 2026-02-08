# 🤖 Moltbot — AI-Powered Slack Assistant

An intelligent Slack bot powered by an agent system with RAG (Retrieval-Augmented Generation), MCP (Model Context Protocol) tool servers, multi-layered memory, and scheduled automation.

Built as an **educational reference architecture** for building production-grade AI agent applications.

---

## What Can Moltbot Do?

| Feature | Example |
|---|---|
| **Channel Summarization** | "Go to #general and summarize the past 24 hours" |
| **Reminders** | "Remind me to send that email in 5 minutes" |
| **Scheduled Messages** | "Post a welcome message to #team every morning at 10 AM" |
| **GitHub Integration** | "Scan #bugs and create a GitHub issue for each problem" |
| **Notion Documentation** | "Create a Notion page summarizing what was discussed in #planning" |
| **Long-term Memory** | Remembers your preferences, decisions, and context across sessions |

---

## Architecture Overview

```
User ──DM──▶ Slack (Socket Mode)
                 │
                 ▼
           slack_app/handlers.py        ← Receives events
                 │
                 ▼
           agent/core.py                ← ReAct loop (Reason → Act → Observe)
                 │
        ┌────────┼────────┐
        ▼        ▼        ▼
   agent/     memory/    rag/
   context    manager    retriever      ← Assembles context window
        │        │        │
        └────────┴────────┘
                 │
                 ▼
           tools/registry.py            ← Unified tool interface
           ┌─────┼─────┐
           ▼     ▼     ▼
        Slack  GitHub  Notion
        tools  (MCP)   (MCP)            ← Executes actions
                │       │
           mcp_servers/client.py        ← Spawns & manages MCP servers
```

### Data Flow for a Typical Request

1. **User sends a message** → Slack delivers it via WebSocket (Socket Mode).
2. **Handler receives it** → `slack_app/handlers.py` passes the text to the agent.
3. **Context assembly** → `agent/context.py` loads memory, optionally queries RAG.
4. **Agent reasoning** → `agent/core.py` sends context + tools to OpenAI (GPT-4o).
5. **Tool execution** → If the LLM requests tool calls, execute them via the registry.
6. **Observation loop** → Feed tool results back to the LLM, repeat until done.
7. **Response** → The final text is sent back to the user in Slack.

---

## Project Structure

```
moltbot/
├── main.py                  # Entry point — boots everything
├── config.py                # Centralized settings from .env
│
├── agent/                   # 🧠 The AI Agent System
│   ├── core.py              # ReAct agent loop (reason → act → observe)
│   ├── prompts.py           # System prompt templates
│   └── context.py           # Context builder (memory + RAG + history)
│
├── memory/                  # 💾 Multi-layered Memory System
│   ├── manager.py           # Read/write across all memory layers
│   ├── heartbeat.py         # Periodic checks and reminder triggers
│   └── store/               # Persistent memory files
│       ├── MEMORY.md        # Curated long-term memory
│       ├── USER.md          # User preferences
│       ├── SOUL.md          # Agent personality/behavior
│       ├── TOOLS.md         # Environment-specific notes
│       ├── heartbeat_state.json  # Scheduler state
│       └── daily/           # YYYY-MM-DD.md daily logs
│
├── rag/                     # 🔍 RAG Knowledge Base
│   ├── indexer.py           # Indexes Slack messages → ChromaDB
│   └── retriever.py         # Semantic search over indexed messages
│
├── tools/                   # 🔧 Agent Tools
│   ├── registry.py          # Central registry → OpenAI function schemas
│   ├── slack_tools.py       # Direct Slack API actions
│   ├── github_tools.py      # Bridge to GitHub MCP server
│   └── notion_tools.py      # Bridge to Notion MCP server
│
├── mcp_servers/             # 🔌 Model Context Protocol Servers
│   ├── client.py            # MCP client — spawns servers, routes calls
│   ├── github_server.py     # Standalone GitHub MCP server
│   └── notion_server.py     # Standalone Notion MCP server
│
├── slack_app/               # 📱 Slack Integration
│   └── handlers.py          # Event handlers (DMs, mentions, commands)
│
└── scheduler/               # ⏰ Job Scheduling
    └── jobs.py              # APScheduler jobs (indexing, heartbeat)
```

---

## The Agent System

### ReAct Pattern

The agent uses the **ReAct** (Reasoning + Acting) pattern:

```
User: "Summarize #general for the past 24 hours and draft my reply"
  │
  ▼
Agent REASONS: "I need to fetch messages from #general first"
  │
  ▼
Agent ACTS: calls fetch_channel_messages(channel_id="C...", hours=24)
  │
  ▼
Agent OBSERVES: receives the message history
  │
  ▼
Agent REASONS: "Now I can summarize and draft a reply"
  │
  ▼
Agent responds with the summary and draft reply
```

The loop has a safety limit of 10 iterations to prevent infinite tool-calling cycles.

### Context Assembly

Before each LLM call, the context builder assembles:

1. **Soul** (`SOUL.md`) — Agent personality and behavior rules
2. **User Profile** (`USER.md`) — Communication preferences
3. **Memory Recall** — Keyword search across `MEMORY.md` + daily logs
4. **RAG Results** — Semantically similar Slack messages (if needed)
5. **Conversation History** — Last 20 messages from the current chat
6. **Instructions** — Static rules for tool usage and safety

---

## Memory System

### Five Layers

| Layer | Storage | Lifetime | Purpose |
|---|---|---|---|
| **Short-term** | In-memory (conversation history) | Session | Current chat context |
| **Working** | In-memory (agent state) | Session | Scratch notes during reasoning |
| **Daily Logs** | `memory/store/daily/YYYY-MM-DD.md` | Days | Raw events and observations |
| **Long-term** | `memory/store/MEMORY.md` | Permanent | Curated decisions and facts |
| **Profile** | `USER.md`, `SOUL.md`, `TOOLS.md` | Permanent | Identity and configuration |

### Mandatory Recall Step

Before answering questions about past context, the agent searches memory files for relevant lines. This prevents the "I don't remember" problem — if it's written down, the agent will find it.

### What Gets Written Where

- **Decisions, commitments, preferences** → `MEMORY.md`
- **Raw events, scratch notes** → `daily/YYYY-MM-DD.md`
- **Setup details, accounts** → `TOOLS.md`
- **User identity, tone preferences** → `USER.md`
- **Heartbeat timestamps, pending reminders** → `heartbeat_state.json`

---

## RAG Knowledge Base

### How Indexing Works

1. The indexer fetches the last 200 messages from each channel the bot is in.
2. Messages are grouped into chunks of ~10 messages (balancing granularity and context).
3. Each chunk is embedded using OpenAI's `text-embedding-3-small` model.
4. Chunks are stored in ChromaDB with metadata (channel, timestamp, message count).
5. The indexer is **idempotent** — re-running it won't create duplicates.

### How Retrieval Works

1. The context builder detects when the user is asking about channel content (via keyword heuristics).
2. The user's question is embedded using the same model.
3. ChromaDB finds the most similar chunks (cosine similarity).
4. The top 5 results are injected into the system prompt as context.

### When RAG Triggers

The system uses heuristics to decide when to query RAG:
- **Triggers:** Channel mentions (#general), content keywords (summarize, discussed), time keywords (yesterday, today)
- **Skips:** Simple commands (set a reminder), meta questions (what can you do?)

---

## MCP (Model Context Protocol)

### Why MCP?

MCP decouples the agent from tool implementations. The agent knows *what* tools exist (via schemas) but doesn't know *how* they work internally. This means:

- **Swap servers** without changing agent code
- **Version servers** independently
- **Share servers** across different agents
- **Test servers** in isolation

### Architecture

```
Agent                    MCP Client              MCP Servers
  │                         │                        │
  │  call_tool("create_   │                        │
  │  issue", {...})        │                        │
  │ ───────────────────▶   │                        │
  │                         │  JSON-RPC over stdio   │
  │                         │ ─────────────────────▶ │  github_server.py
  │                         │                        │  (PyGithub API calls)
  │                         │ ◀───────────────────── │
  │ ◀─────────────────────  │                        │
  │  "✅ Issue created"    │                        │
```

Each MCP server runs as a **subprocess** communicating via stdin/stdout. The MCP client manages their lifecycle and routes tool calls automatically.

---

## Scheduler

### Jobs

| Job | Frequency | Purpose |
|---|---|---|
| **RAG Indexing** | Every 30 min (configurable) | Re-index Slack channel messages |
| **Heartbeat** | Every 5 min (configurable) | Process due reminders and scheduled messages |

### How Reminders Work

1. User says "remind me to send an email in 5 minutes"
2. Agent calls `schedule_reminder` tool → stores in `heartbeat_state.json`
3. Heartbeat job runs every 5 minutes → checks for due reminders
4. When due, sends a DM: "⏰ **Reminder:** send an email"

### How Scheduled Messages Work

1. User says "post a welcome message to #general every morning at 10 AM"
2. Agent calls `schedule_channel_message` → stores in `heartbeat_state.json`
3. Heartbeat checks → posts when due → re-schedules for tomorrow (if recurring)

---

## Setup Guide

### Prerequisites

- Python 3.11+
- A Slack workspace where you can create apps
- An OpenAI API key
- (Optional) GitHub Personal Access Token
- (Optional) Notion Internal Integration Token

### 1. Create a Slack App

1. Go to [api.slack.com/apps](https://api.slack.com/apps) and create a new app.
2. Under **OAuth & Permissions**, add these Bot Token Scopes:
   - `app_mentions:read` — Read @mentions
   - `channels:history` — Read channel messages
   - `channels:read` — List channels
   - `chat:write` — Send messages
   - `groups:history` — Read private channel messages
   - `groups:read` — List private channels
   - `im:history` — Read DMs
   - `im:read` — List DMs
   - `im:write` — Open DMs
   - `reactions:write` — Add reactions (thinking indicator)
3. Under **Socket Mode**, enable it and generate an App-Level Token (`connections:write` scope).
4. Under **Event Subscriptions**, subscribe to:
   - `message.im` — DM messages
   - `app_mention` — @mentions
5. Install the app to your workspace and copy the **Bot User OAuth Token** (`xoxb-...`).

### 2. Configure Environment

```bash
cd moltbot
cp .env.example .env
# Edit .env with your actual tokens
```

### 3. Install Dependencies

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 4. Run

```bash
python main.py
```

You should see:
```
🤖 Moltbot is running!
   Send a DM or @mention me in a channel.
```

### 5. Test

- **DM the bot** in Slack and say "Hello!"
- **@mention it** in a channel: "@Moltbot summarize this channel"
- **Use the slash command**: `/moltbot remind me to check email in 5 minutes`

---

## Available Tools

| Tool | Source | Description |
|---|---|---|
| `fetch_channel_messages` | Slack | Retrieve messages from a channel |
| `post_message` | Slack | Post a message to a channel |
| `schedule_reminder` | Slack + Memory | Schedule a reminder (delivered via DM) |
| `schedule_channel_message` | Slack + Memory | Schedule a recurring channel message |
| `list_channels` | Slack | List channels the bot is in |
| `save_to_memory` | Memory | Persist a fact to long-term memory |
| `create_repository` | GitHub (MCP) | Create a new GitHub repo |
| `create_issue` | GitHub (MCP) | Create a GitHub issue |
| `list_issues` | GitHub (MCP) | List issues on a repo |
| `get_repository` | GitHub (MCP) | Get repo details |
| `create_notion_page` | Notion (MCP) | Create a Notion page |
| `search_notion_pages` | Notion (MCP) | Search Notion pages |
| `append_to_notion_page` | Notion (MCP) | Append content to a page |

---

## Key Design Decisions

1. **Socket Mode** for Slack → No public URL or ngrok needed during development.
2. **stdio transport** for MCP → Servers run as subprocesses with clean isolation.
3. **OpenAI function calling** → The LLM decides which tools to use; we just execute.
4. **ChromaDB** for RAG → Lightweight, local, persistent, no external service needed.
5. **File-based memory** → Human-readable, version-controllable, inspectable.
6. **APScheduler** in-process → No Redis/Celery dependency; simple enough for learning.
7. **Dependency injection** → All components receive their dependencies via constructors, making them testable and decoupled.

---

## Extending Moltbot

### Adding a New Tool

1. **If it's a direct API call** (like Slack):
   - Add the method to `tools/slack_tools.py` (or create a new `tools/xyz_tools.py`)
   - Register it in `tools/registry.py` with a schema and handler

2. **If it should be an MCP server**:
   - Create `mcp_servers/xyz_server.py` with `@mcp.tool()` decorators
   - Add the server to `mcp_servers/client.py`'s `connect_all()` method
   - Create `tools/xyz_tools.py` as a bridge class
   - Register the tools in `tools/registry.py`

### Adding a New Memory Layer

1. Create the new file in `memory/store/` (e.g., `PROJECTS.md`)
2. Add read/write methods to `memory/manager.py`
3. Include the new data in `agent/context.py`'s context building

### Deploying to Production

For production use, consider:
- Replace Socket Mode with HTTP endpoints behind a load balancer
- Use a proper database for conversation history (Redis, PostgreSQL)
- Run MCP servers as long-lived services instead of subprocesses
- Add authentication and multi-user support
- Use a task queue (Celery) for heavy jobs like indexing

---

## Tech Stack

| Component | Technology | Why |
|---|---|---|
| Language | Python 3.11+ | Best ecosystem for AI/ML, great Slack SDK |
| Slack | slack-bolt (AsyncApp) | Official framework, Socket Mode support |
| LLM | OpenAI GPT-4o | Function calling, strong reasoning |
| Embeddings | text-embedding-3-small | Fast, cheap, good quality |
| Vector Store | ChromaDB | Local, persistent, easy to use |
| MCP | FastMCP (Python SDK) | Official SDK, decorator-based API |
| GitHub API | PyGithub | Well-maintained, Pythonic interface |
| Notion API | notion-client | Official Python client |
| Scheduling | APScheduler | In-process, async-compatible |

---

## License

MIT — Use this as a learning resource, modify it, build on it.
