"""
mcp_servers/ — Model Context Protocol (MCP) Servers.

MCP is an open protocol that standardizes how LLMs access external
tools and data sources. Think of it as a "USB-C port for AI" — a
universal interface that any LLM client can plug into.

Architecture:
  • github_server.py  → Standalone MCP server exposing GitHub tools.
  • notion_server.py  → Standalone MCP server exposing Notion tools.
  • client.py         → MCP client that spawns the servers as
                        subprocesses (via stdio transport) and routes
                        tool calls from the agent to the right server.

Why MCP instead of direct API calls?
  → Decoupling. The agent doesn't know *how* to call GitHub/Notion —
    it only knows the tool schemas. The MCP servers handle the API
    details. You can swap, version, or share servers independently.
"""
