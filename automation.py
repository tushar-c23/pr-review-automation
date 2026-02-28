"""
Automated PR Review System for Cursor

This script is designed to be run from within Cursor. It finds PRs in the Svava
organization that need review and outputs instructions for Cursor to review them.

Usage:
    Run this script in Cursor, then use the output to trigger PR reviews.
    Or use the Cursor rule file to automatically review PRs.
"""

import json
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

GITHUB_ORG = "Svava"
REVIEWED_PRS_FILE = Path.home() / ".cursor" / "reviewed_prs.json"
SLACK_USER_ID = "U07JZS0LKFF"


@dataclass
class PRInfo:
    owner: str
    repo: str
    number: int
    title: str
    author: str
    url: str
    created_at: str
    head_sha: str


def load_reviewed_prs() -> set[str]:
    """Load the set of already reviewed PR identifiers."""
    if REVIEWED_PRS_FILE.exists():
        try:
            data = json.loads(REVIEWED_PRS_FILE.read_text())
            return set(data.get("reviewed", []))
        except (json.JSONDecodeError, KeyError):
            pass
    return set()


def save_reviewed_pr(pr_id: str) -> None:
    """Mark a PR as reviewed."""
    reviewed = load_reviewed_prs()
    reviewed.add(pr_id)
    REVIEWED_PRS_FILE.parent.mkdir(parents=True, exist_ok=True)
    REVIEWED_PRS_FILE.write_text(json.dumps({"reviewed": list(reviewed)}))


def get_pr_identifier(pr: PRInfo) -> str:
    """Get a unique identifier for a PR."""
    return f"{pr.owner}/{pr.repo}#{pr.number}@{pr.head_sha}"


def format_cursor_review_prompt(pr: PRInfo) -> str:
    """Generate a prompt for Cursor to review the PR."""
    return f"""
================================================================================
PR REVIEW REQUEST
================================================================================

Please review the following Pull Request:

Repository: {pr.owner}/{pr.repo}
PR Number: #{pr.number}
Title: {pr.title}
Author: {pr.author}
URL: {pr.url}

INSTRUCTIONS FOR CURSOR:
1. Use the GitHub MCP tools to fetch the PR details:
   - Call `pull_request_read` with method="get" to get PR details
   - Call `pull_request_read` with method="get_diff" to get the diff
   - Call `pull_request_read` with method="get_files" to get changed files

2. Review the code focusing on:
   - Code Quality: Naming conventions, structure, design patterns
   - Potential Bugs: Null checks, edge cases, error handling
   - Security: Input validation, secrets exposure, injection risks
   - Performance: N+1 queries, unnecessary loops, memory leaks
   - Tests: Coverage gaps, test quality
   - Documentation: Missing docstrings, unclear code

3. Submit your review:
   - Use `pull_request_review_write` with method="create" and event="COMMENT"
   - Add inline comments using `add_comment_to_pending_review` for specific issues

4. Notify via Slack:
   - Use `slack_send_message` to send a DM to user {SLACK_USER_ID}
   - Include: PR title, repo, author, summary of findings, and PR link

================================================================================
"""


def print_review_instructions(prs: list[PRInfo]) -> None:
    """Print instructions for reviewing PRs."""
    if not prs:
        print("No PRs found that need review.")
        return

    print(f"\nFound {len(prs)} PR(s) to review:\n")
    
    for i, pr in enumerate(prs, 1):
        print(f"{i}. {pr.owner}/{pr.repo}#{pr.number}: {pr.title}")
        print(f"   Author: {pr.author}")
        print(f"   URL: {pr.url}")
        print()

    print("\n" + "=" * 80)
    print("TO REVIEW THESE PRs IN CURSOR:")
    print("=" * 80)
    print("""
Option 1: Ask Cursor directly
------------------------------
Copy and paste this into Cursor chat:

"Review PR #{number} in {owner}/{repo}. Fetch the diff using GitHub MCP tools,
analyze the code for bugs, security issues, performance problems, and code quality.
Then submit a review comment and notify me on Slack."

Option 2: Use the automated review command
------------------------------------------
Run: python automation.py review <owner> <repo> <pr_number>

This will output detailed instructions for Cursor to review the specific PR.
""")


def main():
    """Main entry point."""
    args = sys.argv[1:]
    
    if not args:
        print(__doc__)
        print("\nCommands:")
        print("  list              - List open PRs in Svava org that need review")
        print("  review <owner> <repo> <pr_number> - Generate review prompt for a specific PR")
        print("  mark-reviewed <owner> <repo> <pr_number> <sha> - Mark a PR as reviewed")
        print()
        return

    command = args[0]

    if command == "list":
        print("To list PRs needing review, ask Cursor:")
        print()
        print(f'  "List all open PRs in the {GITHUB_ORG} organization that need review.')
        print('   Use the GitHub MCP search_pull_requests tool with query')
        print(f'   \\"org:{GITHUB_ORG} is:open review:required\\"."')
        print()

    elif command == "review" and len(args) >= 4:
        owner, repo, pr_number = args[1], args[2], args[3]
        pr = PRInfo(
            owner=owner,
            repo=repo,
            number=int(pr_number),
            title="(fetch from GitHub)",
            author="(fetch from GitHub)",
            url=f"https://github.com/{owner}/{repo}/pull/{pr_number}",
            created_at=datetime.now(timezone.utc).isoformat(),
            head_sha="(fetch from GitHub)",
        )
        print(format_cursor_review_prompt(pr))

    elif command == "mark-reviewed" and len(args) >= 5:
        owner, repo, pr_number, sha = args[1], args[2], args[3], args[4]
        pr_id = f"{owner}/{repo}#{pr_number}@{sha}"
        save_reviewed_pr(pr_id)
        print(f"Marked as reviewed: {pr_id}")

    else:
        print(f"Unknown command or missing arguments: {' '.join(args)}")
        print("Run without arguments to see usage.")


if __name__ == "__main__":
    main()
