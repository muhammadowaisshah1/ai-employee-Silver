# Email MCP Server

Gmail integration for Claude Code via the Model Context Protocol.

Exposes three tools:
- **send_email** — Send an email immediately
- **draft_email** — Save to Gmail Drafts (no send)
- **search_emails** — Search with Gmail query syntax

---

## Installation

```bash
cd mcp-servers/email-mcp
npm install
```

---

## Environment Variables

| Variable | Description | Example |
|----------|-------------|---------|
| `GMAIL_CREDENTIALS` | Absolute path to `credentials.json` | `D:/Digital_FTEs/Silver Tier/credentials.json` |
| `GMAIL_TOKEN` | Absolute path to `token.json` | `D:/Digital_FTEs/Silver Tier/token.json` |

---

## Claude Code Configuration

The MCP server is registered in `~/.claude/settings.json`:

```json
{
  "mcpServers": {
    "email": {
      "command": "node",
      "args": ["D:/Digital_FTEs/Silver Tier/mcp-servers/email-mcp/index.js"],
      "env": {
        "GMAIL_CREDENTIALS": "D:/Digital_FTEs/Silver Tier/credentials.json",
        "GMAIL_TOKEN": "D:/Digital_FTEs/Silver Tier/token.json"
      }
    }
  }
}
```

---

## Test Standalone

```bash
# List available tools
node test_mcp.js

# Manual test — create a draft
echo '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"draft_email","arguments":{"to":"test@example.com","subject":"MCP Test","body":"Hello from MCP"}}}' | GMAIL_CREDENTIALS=../../credentials.json GMAIL_TOKEN=../../token.json node index.js
```

---

## Tool Reference

### send_email
```json
{
  "to": "recipient@example.com",
  "subject": "Hello",
  "body": "Plain text body",
  "html_body": "<p>Optional HTML</p>"
}
```

### draft_email
```json
{
  "to": "recipient@example.com",
  "subject": "Hello",
  "body": "Plain text body"
}
```

### search_emails
```json
{
  "query": "is:unread from:boss@company.com",
  "max_results": 10
}
```

#### Gmail query examples
| Query | Meaning |
|-------|---------|
| `is:unread` | All unread messages |
| `from:someone@example.com` | From specific sender |
| `subject:invoice` | Subject contains "invoice" |
| `is:unread label:important` | Unread + important |
| `after:2026/01/01` | Received after date |
| `has:attachment` | Has attachments |
