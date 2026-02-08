"""
scheduler/ — Background Job Scheduling.

Uses APScheduler to run periodic and one-off tasks inside the
same Python process (no external queue like Redis/Celery needed).

  • jobs.py → Defines all scheduled jobs:
      - RAG indexing (re-index Slack channels on a timer)
      - Heartbeat checks (periodic health/reminder triggers)
      - Scheduled messages (post to a channel at a given time)
      - Reminders (DM the user at a given time)
"""
