"""
slack_app/ — Slack Integration Layer.

This package handles all communication with Slack via the Bolt framework.
  • handlers.py → Event handlers for messages, app mentions, and commands.

We use Socket Mode (WebSocket) instead of HTTP webhooks, which means
no public URL or ngrok tunnel is needed during development.
"""
