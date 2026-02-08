"""
mcp_servers/github_server.py — GitHub MCP Server.

This is a standalone MCP server that exposes GitHub operations as tools.
It runs as a subprocess, communicating with the main app via stdio
(stdin/stdout) using the MCP protocol.

Tools exposed:
  • create_repository  → Create a new GitHub repository
  • create_issue       → Create an issue on a repository
  • list_issues        → List open issues on a repository
  • get_repository     → Get repository details

How MCP works:
  1. The main app (mcp_servers/client.py) spawns this script as a subprocess.
  2. The MCP client sends JSON-RPC messages over stdin.
  3. This server processes them and responds over stdout.
  4. The agent never talks to GitHub directly — it goes through MCP.

To test this server standalone:
  python -m mcp_servers.github_server

Or with the MCP CLI:
  mcp dev mcp_servers/github_server.py
"""

import os
import logging

from github import Github, GithubException
from mcp.server.fastmcp import FastMCP

# ──────────────────────────────────────────────────────────
# Server Setup
# ──────────────────────────────────────────────────────────
# FastMCP provides a high-level decorator API for defining tools.
# It automatically generates the JSON schemas that MCP clients
# need to discover and call our tools.

mcp = FastMCP(
    "github",
    description="GitHub integration server — create repos, issues, and more.",
)

logger = logging.getLogger(__name__)


def _get_github_client() -> Github:
    """
    Create a PyGithub client using the token from the environment.

    We read the token at call time (not import time) so that:
      1. The server can be imported without the token set.
      2. Token rotation doesn't require a restart.
    """
    token = os.environ.get("GITHUB_PERSONAL_ACCESS_TOKEN", "")
    if not token:
        raise ValueError(
            "GITHUB_PERSONAL_ACCESS_TOKEN is not set. "
            "Add it to your .env file."
        )
    return Github(token)


# ──────────────────────────────────────────────────────────
# Tool Definitions
# ──────────────────────────────────────────────────────────
# Each @mcp.tool() function becomes an MCP tool. The function
# signature and docstring are used to generate the tool schema.

@mcp.tool()
def create_repository(
    name: str,
    description: str = "",
    private: bool = False,
) -> str:
    """
    Create a new GitHub repository.

    Args:
        name: Repository name (e.g., "my-new-project").
        description: Short description of the repository.
        private: Whether the repo should be private (default: public).

    Returns:
        A confirmation message with the repository URL.
    """
    try:
        gh = _get_github_client()
        user = gh.get_user()
        repo = user.create_repo(
            name=name,
            description=description,
            private=private,
            auto_init=True,  # Creates a README so the repo isn't empty
        )
        return f"✅ Repository created: {repo.html_url}"
    except GithubException as e:
        return f"❌ GitHub error: {e.data.get('message', str(e))}"
    except Exception as e:
        return f"❌ Error creating repository: {e}"


@mcp.tool()
def create_issue(
    repo_name: str,
    title: str,
    body: str = "",
    labels: list[str] | None = None,
) -> str:
    """
    Create a GitHub issue on a repository.

    Args:
        repo_name: Full repo name (e.g., "username/repo-name").
        title: Issue title.
        body: Issue body/description (Markdown supported).
        labels: Optional list of label names to apply.

    Returns:
        A confirmation message with the issue URL.
    """
    try:
        gh = _get_github_client()
        repo = gh.get_repo(repo_name)
        issue = repo.create_issue(
            title=title,
            body=body,
            labels=labels or [],
        )
        return f"✅ Issue created: {issue.html_url}"
    except GithubException as e:
        return f"❌ GitHub error: {e.data.get('message', str(e))}"
    except Exception as e:
        return f"❌ Error creating issue: {e}"


@mcp.tool()
def list_issues(
    repo_name: str,
    state: str = "open",
    limit: int = 10,
) -> str:
    """
    List issues on a GitHub repository.

    Args:
        repo_name: Full repo name (e.g., "username/repo-name").
        state: Filter by state — "open", "closed", or "all".
        limit: Maximum number of issues to return.

    Returns:
        A formatted list of issues with titles and URLs.
    """
    try:
        gh = _get_github_client()
        repo = gh.get_repo(repo_name)
        issues = repo.get_issues(state=state)

        lines = []
        for i, issue in enumerate(issues):
            if i >= limit:
                break
            labels = ", ".join(l.name for l in issue.labels)
            label_str = f" [{labels}]" if labels else ""
            lines.append(f"• #{issue.number}: {issue.title}{label_str}")
            lines.append(f"  {issue.html_url}")

        if not lines:
            return f"No {state} issues found in {repo_name}."

        return "\n".join(lines)
    except GithubException as e:
        return f"❌ GitHub error: {e.data.get('message', str(e))}"
    except Exception as e:
        return f"❌ Error listing issues: {e}"


@mcp.tool()
def get_repository(repo_name: str) -> str:
    """
    Get details about a GitHub repository.

    Args:
        repo_name: Full repo name (e.g., "username/repo-name").

    Returns:
        Repository details including description, stars, and language.
    """
    try:
        gh = _get_github_client()
        repo = gh.get_repo(repo_name)
        return (
            f"📦 {repo.full_name}\n"
            f"Description: {repo.description or 'N/A'}\n"
            f"Language: {repo.language or 'N/A'}\n"
            f"Stars: {repo.stargazers_count}\n"
            f"Forks: {repo.forks_count}\n"
            f"Open issues: {repo.open_issues_count}\n"
            f"URL: {repo.html_url}"
        )
    except GithubException as e:
        return f"❌ GitHub error: {e.data.get('message', str(e))}"
    except Exception as e:
        return f"❌ Error fetching repository: {e}"


# ──────────────────────────────────────────────────────────
# Entry point — run this file directly to start the server
# ──────────────────────────────────────────────────────────
if __name__ == "__main__":
    mcp.run(transport="stdio")
