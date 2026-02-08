"""
tools/ — Agent Tool Definitions.

Each file defines a set of tools the agent can invoke via OpenAI
function calling. Tools are registered in a central registry so
the agent can discover them dynamically.

  • registry.py     → Central registry that collects all tools into
                      OpenAI function-calling schemas.
  • slack_tools.py  → Slack API actions (fetch messages, post, schedule).
  • github_tools.py → GitHub actions via MCP server (create repo, issue).
  • notion_tools.py → Notion actions via MCP server (create page).
"""
