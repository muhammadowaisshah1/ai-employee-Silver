# Email MCP Server — Usage Guide

Gmail integration for Claude Code via the Model Context Protocol.

---

## Quick Start

### 1. Verify Configuration

The MCP server is registered in `~/.claude/settings.json`:

```json
{
  "mcpServers": {
    "email": {
      "command": "node",
      "args": ["D:/Digital_FTEs/Silver Tier/mcp-servers/email-mcp/index.js"],
      "env": {
        "GMAIL_CREDENTIALS": "D:/Digital_FTEs/Silver Tier/credentials.json",
        "GMAIL_TOKEN":       "D:/Digital_FTEs/Silver Tier/token.json"
      }
    }
  }
}
```

### 2. Regenerate Token (first time or after scope change)

```bash
cd mcp-servers/email-mcp
node gmail_auth.js
```

Opens a browser for Google consent. Grants three scopes:
- `gmail.readonly` — for `search_emails`
- `gmail.compose` — for `draft_email`
- `gmail.send`    — for `send_email`

---

## Running Tests

### Test 1: Verify tools are exposed

```bash
node test_standalone.js
# Expected: PASS — tools/list returned all 3 tools: send_email, draft_email, search_emails
```

### Test 2: Create a real Gmail draft

```bash
node test_draft.js
# Expected: PASS — Draft created successfully!
#           Draft ID: r65848...
#           Check Gmail Drafts to confirm.
```

### Test 3: Full suite (tools/list + draft + search)

```bash
node test_mcp.js
# Runs all 3 tests sequentially
```

---

## How Claude Code Uses It

Claude Code automatically spawns the MCP server when the session starts.
The server runs **on demand** — it is not a background service.

### Available Tools

| Tool | Description |
|------|-------------|
| `send_email` | Send immediately via Gmail |
| `draft_email` | Save to Gmail Drafts (no send) |
| `search_emails` | Search with Gmail query syntax |

---

## Example Prompts for Claude Code

Once you restart Claude Code, use natural language:

### Drafting
```
"Draft an email to john@example.com about the meeting rescheduled to Friday 3pm"

"Create a draft reply to the invoice from sarah@company.com — say we'll pay within 5 days"
```

### Sending
```
"Send a thank you email to client@company.com for the referral — keep it short and professional"

"Send a follow-up to leads@prospect.com about our AI automation services"
```

### Searching
```
"Search my emails for anything unread from LinkedIn in the last week"

"Find all emails with subject containing 'invoice' from the last 30 days"

"Show me unread emails marked important"
```

### Gmail Search Query Examples

| Query | Meaning |
|-------|---------|
| `is:unread` | All unread messages |
| `from:someone@example.com` | From specific sender |
| `subject:invoice` | Subject contains "invoice" |
| `is:unread label:important` | Unread + important |
| `after:2026/01/01` | Received after date |
| `has:attachment` | Has attachments |
| `from:linkedin.com is:unread` | Unread LinkedIn emails |

---

## Troubleshooting

### Server not found / tools not appearing

1. Check `~/.claude/settings.json` — verify the `args` path is correct
2. Verify the file exists: `ls "D:/Digital_FTEs/Silver Tier/mcp-servers/email-mcp/index.js"`
3. Restart Claude Code completely (not just the terminal)
4. Run `node test_standalone.js` — if this passes, the server works

### Authentication failed / token expired

```bash
# Delete old token and re-authenticate
del "D:\Digital_FTEs\Silver Tier\token.json"
node gmail_auth.js
```

### "Insufficient Permission" error

Your token was created with wrong scopes. Regenerate:

```bash
node gmail_auth.js
# Make sure to click "Allow" for ALL permissions in the Google consent screen
```

### draft_email / send_email fails but search_emails works

Same as above — missing `gmail.compose` or `gmail.send` scope.
Run `node gmail_auth.js` to regenerate token with all scopes.

### API quota exceeded

Gmail API has a daily quota. If exceeded:
- Wait 24 hours for quota reset
- Or go to Google Cloud Console → APIs → Gmail API → Quotas to check

### Server crashes on startup

```bash
# Check Node.js version (requires Node 18+)
node --version

# Check dependencies are installed
cd mcp-servers/email-mcp
npm install
```

---

## File Structure

```
mcp-servers/email-mcp/
├── index.js          ← MCP server (main file)
├── gmail_auth.js     ← One-time OAuth2 token generator
├── test_standalone.js← Test: tools/list only
├── test_draft.js     ← Test: create a real Gmail draft
├── test_mcp.js       ← Full test suite
├── package.json
├── USAGE.md          ← This file
└── node_modules/
```

Credentials live in the project root (gitignored):
```
Silver Tier/
├── credentials.json  ← Google OAuth2 client (DO NOT COMMIT)
└── token.json        ← Access + refresh tokens (DO NOT COMMIT)
```

---

## Security

- `credentials.json` and `token.json` are in `.gitignore`
- The MCP server only runs when Claude Code is active — not a persistent background process
- Token auto-refreshes when expired (saved back to `token.json` automatically)
- All Gmail operations are scoped to the authenticated account only
