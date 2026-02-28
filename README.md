# PR Review Automation for Cursor

Automated L1 code reviews for GitHub Pull Requests using Cursor's AI capabilities.

## How It Works

Instead of using a separate server with Claude API, this system leverages Cursor directly to perform PR reviews using its built-in GitHub and Slack MCP integrations.

## Usage

### Option 1: Ask Cursor Directly

Simply ask Cursor to review a PR:

```
Review PR #42 in Svava/backend-api
```

Cursor will:
1. Fetch the PR details and diff using GitHub MCP
2. Analyze the code for issues
3. Submit a review comment on the PR
4. Send you a Slack DM notification

### Option 2: Use the Helper Script

List PRs needing review:
```bash
python automation.py list
```

Generate a review prompt for a specific PR:
```bash
python automation.py review Svava backend-api 42
```

### Option 3: Review Multiple PRs

Ask Cursor:
```
Find all open PRs in the Svava organization that need review and review them one by one.
```

## Review Focus Areas

The L1 review checks for:

- **Code Quality**: Naming, structure, patterns, organization
- **Potential Bugs**: Null checks, edge cases, error handling
- **Security**: Input validation, secrets, injection risks
- **Performance**: N+1 queries, loops, memory leaks
- **Tests**: Coverage gaps, test quality
- **Documentation**: Missing docstrings, unclear code

## Cursor Rule

The `.cursor/rules/pr-review.mdc` file contains instructions that Cursor follows when reviewing PRs. This ensures consistent, thorough reviews.

## Notifications

After each review, you'll receive a Slack DM with:
- PR title and number
- Repository name
- Author
- Summary of findings by category
- Link to the PR

## Setup

1. Ensure you have GitHub MCP configured in Cursor
2. Ensure you have Slack MCP configured in Cursor
3. Open this project in Cursor
4. Ask Cursor to review PRs!

No API keys or external services required - everything runs through Cursor's MCP integrations.
