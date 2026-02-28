"""
Automated PR Review System

A Flask webhook server that listens for GitHub PR events, performs L1 code reviews
using Claude, publishes review comments, and sends Slack DM notifications.
"""

import hashlib
import hmac
import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import anthropic
import requests
from flask import Flask, jsonify, request

app = Flask(__name__)
executor = ThreadPoolExecutor(max_workers=3)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

GITHUB_WEBHOOK_SECRET = os.environ.get("GITHUB_WEBHOOK_SECRET", "")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
SLACK_USER_ID = os.environ.get("SLACK_USER_ID", "U07JZS0LKFF")

GITHUB_API_BASE = "https://api.github.com"

REVIEW_PROMPT = """You are an expert code reviewer performing an L1 (first-level) review of a pull request.

Analyze the following PR diff and provide a structured review focusing on:

1. **Code Quality**: Naming conventions, structure, design patterns, code organization
2. **Potential Bugs**: Null/undefined checks, edge cases, error handling, race conditions
3. **Security**: Input validation, secrets exposure, injection risks, authentication issues
4. **Performance**: N+1 queries, unnecessary loops, memory leaks, inefficient algorithms
5. **Tests**: Coverage gaps, test quality, missing edge case tests
6. **Documentation**: Missing docstrings, unclear code that needs comments

For each issue found, provide:
- The file path and line number (if applicable)
- The category (one of the 6 above)
- A clear description of the issue
- A suggested fix or improvement

Format your response as JSON with this structure:
{
    "summary": "Brief overall assessment of the PR",
    "issues": [
        {
            "file": "path/to/file.py",
            "line": 42,
            "category": "Potential Bugs",
            "severity": "high|medium|low",
            "description": "Description of the issue",
            "suggestion": "How to fix it"
        }
    ],
    "stats": {
        "code_quality": 0,
        "potential_bugs": 0,
        "security": 0,
        "performance": 0,
        "tests": 0,
        "documentation": 0
    }
}

Be constructive and helpful. Focus on actionable feedback. Don't nitpick minor style issues unless they significantly impact readability.

PR Title: {title}
PR Description: {description}

Changed Files:
{files}

Diff:
{diff}
"""


def verify_github_signature(payload: bytes, signature: str) -> bool:
    """Verify the GitHub webhook signature."""
    if not GITHUB_WEBHOOK_SECRET:
        logger.warning("GITHUB_WEBHOOK_SECRET not set, skipping signature verification")
        return True

    if not signature:
        return False

    expected = "sha256=" + hmac.new(
        GITHUB_WEBHOOK_SECRET.encode(),
        payload,
        hashlib.sha256,
    ).hexdigest()

    return hmac.compare_digest(expected, signature)


def github_api_request(
    method: str,
    endpoint: str,
    data: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> requests.Response:
    """Make a request to the GitHub API."""
    url = f"{GITHUB_API_BASE}{endpoint}"
    default_headers = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github.v3+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if headers:
        default_headers.update(headers)

    return requests.request(
        method,
        url,
        json=data,
        headers=default_headers,
        timeout=30,
    )


def get_pr_details(owner: str, repo: str, pr_number: int) -> dict[str, Any]:
    """Fetch PR details from GitHub."""
    response = github_api_request("GET", f"/repos/{owner}/{repo}/pulls/{pr_number}")
    response.raise_for_status()
    return response.json()


def get_pr_diff(owner: str, repo: str, pr_number: int) -> str:
    """Fetch the PR diff from GitHub."""
    response = github_api_request(
        "GET",
        f"/repos/{owner}/{repo}/pulls/{pr_number}",
        headers={"Accept": "application/vnd.github.v3.diff"},
    )
    response.raise_for_status()
    return response.text


def get_pr_files(owner: str, repo: str, pr_number: int) -> list[dict[str, Any]]:
    """Fetch the list of changed files in the PR."""
    response = github_api_request("GET", f"/repos/{owner}/{repo}/pulls/{pr_number}/files")
    response.raise_for_status()
    return response.json()


def analyze_pr_with_claude(
    title: str,
    description: str,
    files: list[dict[str, Any]],
    diff: str,
) -> dict[str, Any]:
    """Send the PR diff to Claude for analysis."""
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

    files_summary = "\n".join(
        f"- {f['filename']} (+{f['additions']} -{f['deletions']})"
        for f in files
    )

    diff_truncated = diff[:100000] if len(diff) > 100000 else diff

    prompt = REVIEW_PROMPT.format(
        title=title,
        description=description or "No description provided",
        files=files_summary,
        diff=diff_truncated,
    )

    message = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=4096,
        messages=[{"role": "user", "content": prompt}],
    )

    response_text = message.content[0].text

    try:
        json_start = response_text.find("{")
        json_end = response_text.rfind("}") + 1
        if json_start != -1 and json_end > json_start:
            return json.loads(response_text[json_start:json_end])
    except json.JSONDecodeError:
        logger.error("Failed to parse Claude response as JSON")

    return {
        "summary": response_text,
        "issues": [],
        "stats": {
            "code_quality": 0,
            "potential_bugs": 0,
            "security": 0,
            "performance": 0,
            "tests": 0,
            "documentation": 0,
        },
    }


def create_review_comment(
    owner: str,
    repo: str,
    pr_number: int,
    commit_id: str,
    body: str,
    path: str | None = None,
    line: int | None = None,
) -> dict[str, Any]:
    """Create a review comment on the PR."""
    data: dict[str, Any] = {
        "body": body,
        "commit_id": commit_id,
        "event": "COMMENT",
    }

    if path and line:
        data["comments"] = [
            {
                "path": path,
                "line": line,
                "body": body,
            }
        ]
        data.pop("body")

    response = github_api_request(
        "POST",
        f"/repos/{owner}/{repo}/pulls/{pr_number}/reviews",
        data=data,
    )
    response.raise_for_status()
    return response.json()


def submit_pr_review(
    owner: str,
    repo: str,
    pr_number: int,
    commit_id: str,
    review_body: str,
    comments: list[dict[str, Any]],
) -> dict[str, Any]:
    """Submit a complete PR review with inline comments."""
    review_comments = []
    for comment in comments:
        if comment.get("file") and comment.get("line"):
            review_comments.append({
                "path": comment["file"],
                "line": comment["line"],
                "body": f"**[{comment['category']}]** ({comment['severity']})\n\n{comment['description']}\n\n**Suggestion:** {comment['suggestion']}",
            })

    data = {
        "commit_id": commit_id,
        "body": review_body,
        "event": "COMMENT",
        "comments": review_comments,
    }

    response = github_api_request(
        "POST",
        f"/repos/{owner}/{repo}/pulls/{pr_number}/reviews",
        data=data,
    )
    response.raise_for_status()
    return response.json()


def send_slack_notification(
    pr_title: str,
    pr_number: int,
    repo_full_name: str,
    author: str,
    pr_url: str,
    stats: dict[str, int],
) -> bool:
    """Send a Slack DM notification about the completed review."""
    slack_bot_token = os.environ.get("SLACK_BOT_TOKEN")
    if not slack_bot_token:
        logger.warning("SLACK_BOT_TOKEN not set, skipping Slack notification")
        return False

    findings_lines = []
    category_labels = {
        "code_quality": "Code Quality",
        "potential_bugs": "Potential Bugs",
        "security": "Security",
        "performance": "Performance",
        "tests": "Tests",
        "documentation": "Documentation",
    }

    for key, label in category_labels.items():
        count = stats.get(key, 0)
        findings_lines.append(f"• {label}: {count} issue{'s' if count != 1 else ''}")

    message = f"""*PR Review Completed:* "{pr_title}" (#{pr_number})
*Repository:* {repo_full_name}
*Author:* @{author}

*Findings:*
{chr(10).join(findings_lines)}

<{pr_url}|View PR>"""

    try:
        response = requests.post(
            "https://slack.com/api/chat.postMessage",
            headers={
                "Authorization": f"Bearer {slack_bot_token}",
                "Content-Type": "application/json",
            },
            json={
                "channel": SLACK_USER_ID,
                "text": message,
                "mrkdwn": True,
            },
            timeout=10,
        )
        response.raise_for_status()
        result = response.json()
        if not result.get("ok"):
            logger.error(f"Slack API error: {result.get('error')}")
            return False
        return True
    except requests.RequestException as e:
        logger.error(f"Failed to send Slack notification: {e}")
        return False


def process_pr_review(owner: str, repo: str, pr_number: int) -> None:
    """Process a PR review asynchronously."""
    try:
        logger.info(f"Starting review for {owner}/{repo}#{pr_number}")

        pr_details = get_pr_details(owner, repo, pr_number)
        pr_diff = get_pr_diff(owner, repo, pr_number)
        pr_files = get_pr_files(owner, repo, pr_number)

        title = pr_details.get("title", "")
        description = pr_details.get("body", "")
        commit_id = pr_details.get("head", {}).get("sha", "")
        author = pr_details.get("user", {}).get("login", "unknown")
        pr_url = pr_details.get("html_url", "")

        logger.info(f"Analyzing PR with Claude: {title}")
        analysis = analyze_pr_with_claude(title, description, pr_files, pr_diff)

        summary = analysis.get("summary", "Review completed.")
        issues = analysis.get("issues", [])
        stats = analysis.get("stats", {})

        total_issues = sum(stats.values())
        review_body = f"""## Automated L1 Code Review

{summary}

### Summary
- **Total Issues Found:** {total_issues}
- Code Quality: {stats.get('code_quality', 0)}
- Potential Bugs: {stats.get('potential_bugs', 0)}
- Security: {stats.get('security', 0)}
- Performance: {stats.get('performance', 0)}
- Tests: {stats.get('tests', 0)}
- Documentation: {stats.get('documentation', 0)}

---
*This is an automated L1 review. Please address the inline comments below.*
"""

        logger.info(f"Submitting review with {len(issues)} inline comments")
        submit_pr_review(owner, repo, pr_number, commit_id, review_body, issues)

        send_slack_notification(
            pr_title=title,
            pr_number=pr_number,
            repo_full_name=f"{owner}/{repo}",
            author=author,
            pr_url=pr_url,
            stats=stats,
        )

        logger.info(f"Review completed for {owner}/{repo}#{pr_number}")

    except Exception as e:
        logger.exception(f"Error processing PR review: {e}")


@app.route("/health", methods=["GET"])
def health_check():
    """Health check endpoint for Render."""
    return jsonify({"status": "healthy", "service": "pr-review-automation"})


@app.route("/webhook", methods=["POST"])
def github_webhook():
    """Handle GitHub webhook events."""
    signature = request.headers.get("X-Hub-Signature-256", "")
    payload = request.get_data()

    if not verify_github_signature(payload, signature):
        logger.warning("Invalid webhook signature")
        return jsonify({"error": "Invalid signature"}), 401

    event_type = request.headers.get("X-GitHub-Event", "")
    if event_type != "pull_request":
        return jsonify({"message": f"Ignoring event type: {event_type}"}), 200

    data = request.get_json()
    action = data.get("action", "")

    if action not in ("opened", "synchronize", "review_requested"):
        return jsonify({"message": f"Ignoring action: {action}"}), 200

    pr = data.get("pull_request", {})
    repo = data.get("repository", {})

    owner = repo.get("owner", {}).get("login", "")
    repo_name = repo.get("name", "")
    pr_number = pr.get("number")

    if not all([owner, repo_name, pr_number]):
        return jsonify({"error": "Missing required PR information"}), 400

    logger.info(f"Received PR event: {owner}/{repo_name}#{pr_number} ({action})")

    executor.submit(process_pr_review, owner, repo_name, pr_number)

    return jsonify({
        "message": "Review started",
        "pr": f"{owner}/{repo_name}#{pr_number}",
    }), 202


@app.route("/", methods=["GET"])
def index():
    """Root endpoint with service information."""
    return jsonify({
        "service": "PR Review Automation",
        "version": "1.0.0",
        "endpoints": {
            "/": "Service information",
            "/health": "Health check",
            "/webhook": "GitHub webhook endpoint (POST)",
        },
    })


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
