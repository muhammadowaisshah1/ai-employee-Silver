/**
 * email-mcp/index.js
 * ==================
 * MCP server exposing three Gmail tools to Claude Code:
 *   - send_email   : send an email immediately
 *   - draft_email  : save a draft (no send)
 *   - search_emails: search with Gmail query syntax
 *
 * Environment variables (set in Claude Code mcp config):
 *   GMAIL_CREDENTIALS  path to credentials.json (OAuth client)
 *   GMAIL_TOKEN        path to token.json (access + refresh tokens)
 *
 * Transport: stdio (Claude Code spawns this process)
 */

import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { google } from "googleapis";
import { OAuth2Client } from "google-auth-library";
import fs from "fs";
import path from "path";
import { z } from "zod";

// ---------------------------------------------------------------------------
// Logging — write to stderr so it doesn't pollute the stdio MCP channel
// ---------------------------------------------------------------------------
const log  = (...args) => process.stderr.write(`[email-mcp] ${args.join(" ")}\n`);
const warn = (...args) => process.stderr.write(`[email-mcp WARN] ${args.join(" ")}\n`);
const err  = (...args) => process.stderr.write(`[email-mcp ERROR] ${args.join(" ")}\n`);

// ---------------------------------------------------------------------------
// Gmail authentication
// ---------------------------------------------------------------------------

function loadJson(filePath, label) {
  const resolved = path.resolve(filePath);
  if (!fs.existsSync(resolved)) {
    throw new Error(`${label} not found at: ${resolved}`);
  }
  return JSON.parse(fs.readFileSync(resolved, "utf8"));
}

function buildGmailService() {
  const credsPath  = process.env.GMAIL_CREDENTIALS;
  const tokenPath  = process.env.GMAIL_TOKEN;

  if (!credsPath) throw new Error("GMAIL_CREDENTIALS env var is not set.");
  if (!tokenPath)  throw new Error("GMAIL_TOKEN env var is not set.");

  const creds = loadJson(credsPath, "credentials.json");
  const token = loadJson(tokenPath, "token.json");

  // Support both "installed" and "web" credential types
  const { client_id, client_secret, redirect_uris } =
    creds.installed ?? creds.web;

  const oauth2 = new OAuth2Client(
    client_id,
    client_secret,
    redirect_uris[0]
  );

  oauth2.setCredentials(token);

  // Auto-save refreshed token
  oauth2.on("tokens", (newTokens) => {
    const existing = loadJson(tokenPath, "token.json");
    const merged = { ...existing, ...newTokens };
    fs.writeFileSync(path.resolve(tokenPath), JSON.stringify(merged, null, 2));
    log("Token refreshed and saved.");
  });

  return google.gmail({ version: "v1", auth: oauth2 });
}

// ---------------------------------------------------------------------------
// Email helpers
// ---------------------------------------------------------------------------

/**
 * Build an RFC 2822 message and base64url-encode it for the Gmail API.
 */
function buildRawMessage({ to, subject, body, from = "me", htmlBody = null }) {
  const boundary = `boundary_${Date.now()}`;
  const hasHtml = Boolean(htmlBody);

  let mime;
  if (hasHtml) {
    mime = [
      `From: ${from}`,
      `To: ${to}`,
      `Subject: ${subject}`,
      "MIME-Version: 1.0",
      `Content-Type: multipart/alternative; boundary="${boundary}"`,
      "",
      `--${boundary}`,
      "Content-Type: text/plain; charset=UTF-8",
      "",
      body,
      "",
      `--${boundary}`,
      "Content-Type: text/html; charset=UTF-8",
      "",
      htmlBody,
      "",
      `--${boundary}--`,
    ].join("\r\n");
  } else {
    mime = [
      `From: ${from}`,
      `To: ${to}`,
      `Subject: ${subject}`,
      "MIME-Version: 1.0",
      "Content-Type: text/plain; charset=UTF-8",
      "",
      body,
    ].join("\r\n");
  }

  // Base64url encode (URL-safe, no padding)
  return Buffer.from(mime)
    .toString("base64")
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
}

/**
 * Extract a header value from a Gmail message object.
 */
function getHeader(headers, name) {
  return (
    headers.find(
      (h) => h.name.toLowerCase() === name.toLowerCase()
    )?.value ?? ""
  );
}

// ---------------------------------------------------------------------------
// Tool result helpers
// ---------------------------------------------------------------------------
function textResult(text) {
  return { content: [{ type: "text", text }] };
}
function jsonResult(obj) {
  return textResult(JSON.stringify(obj, null, 2));
}
function errorResult(message) {
  return {
    content: [{ type: "text", text: `Error: ${message}` }],
    isError: true,
  };
}

// ---------------------------------------------------------------------------
// MCP server setup
// ---------------------------------------------------------------------------

const server = new McpServer({
  name: "email-mcp-server",
  version: "1.0.0",
});

// Lazy-initialise the Gmail service so auth errors surface as tool errors
let gmailService = null;
function getGmail() {
  if (!gmailService) {
    gmailService = buildGmailService();
    log("Gmail service initialised.");
  }
  return gmailService;
}

// ---------------------------------------------------------------------------
// Tool: send_email
// ---------------------------------------------------------------------------
server.registerTool(
  "send_email",
  {
    title: "Send Email",
    description:
      "Send an email immediately via Gmail. Returns the sent message ID.",
    inputSchema: z.object({
      to: z.string().describe("Recipient email address"),
      subject: z.string().describe("Email subject line"),
      body: z.string().describe("Plain-text email body"),
      html_body: z
        .string()
        .optional()
        .describe("Optional HTML version of the body"),
    }),
  },
  async ({ to, subject, body, html_body }) => {
    log(`send_email → to=${to} subject="${subject}"`);
    try {
      const gmail = getGmail();
      const raw = buildRawMessage({ to, subject, body, htmlBody: html_body });

      const response = await gmail.users.messages.send({
        userId: "me",
        requestBody: { raw },
      });

      const result = {
        success: true,
        messageId: response.data.id,
        threadId: response.data.threadId,
        to,
        subject,
      };
      log(`send_email OK — messageId=${result.messageId}`);
      return jsonResult(result);
    } catch (e) {
      err(`send_email failed: ${e.message}`);
      return errorResult(
        `Failed to send email to ${to}: ${e.message}`
      );
    }
  }
);

// ---------------------------------------------------------------------------
// Tool: draft_email
// ---------------------------------------------------------------------------
server.registerTool(
  "draft_email",
  {
    title: "Draft Email",
    description:
      "Save an email as a Gmail draft without sending it. Returns the draft ID.",
    inputSchema: z.object({
      to: z.string().describe("Recipient email address"),
      subject: z.string().describe("Email subject line"),
      body: z.string().describe("Plain-text email body"),
      html_body: z
        .string()
        .optional()
        .describe("Optional HTML version of the body"),
    }),
  },
  async ({ to, subject, body, html_body }) => {
    log(`draft_email → to=${to} subject="${subject}"`);
    try {
      const gmail = getGmail();
      const raw = buildRawMessage({ to, subject, body, htmlBody: html_body });

      const response = await gmail.users.drafts.create({
        userId: "me",
        requestBody: {
          message: { raw },
        },
      });

      const result = {
        success: true,
        draftId: response.data.id,
        messageId: response.data.message?.id,
        to,
        subject,
      };
      log(`draft_email OK — draftId=${result.draftId}`);
      return jsonResult(result);
    } catch (e) {
      err(`draft_email failed: ${e.message}`);
      return errorResult(
        `Failed to create draft to ${to}: ${e.message}`
      );
    }
  }
);

// ---------------------------------------------------------------------------
// Tool: search_emails
// ---------------------------------------------------------------------------
server.registerTool(
  "search_emails",
  {
    title: "Search Emails",
    description:
      "Search Gmail using Gmail query syntax (e.g. 'is:unread from:boss@company.com'). " +
      "Returns message metadata including sender, subject, snippet, and date.",
    inputSchema: z.object({
      query: z
        .string()
        .describe(
          "Gmail search query, e.g. 'is:unread', 'from:someone@example.com subject:invoice'"
        ),
      max_results: z
        .number()
        .int()
        .min(1)
        .max(50)
        .optional()
        .default(10)
        .describe("Maximum number of results to return (1–50, default 10)"),
    }),
  },
  async ({ query, max_results = 10 }) => {
    log(`search_emails → query="${query}" maxResults=${max_results}`);
    try {
      const gmail = getGmail();

      // Step 1: list matching message IDs
      const listResponse = await gmail.users.messages.list({
        userId: "me",
        q: query,
        maxResults: max_results,
      });

      const messageStubs = listResponse.data.messages ?? [];
      if (messageStubs.length === 0) {
        return jsonResult({ emails: [], total: 0, query });
      }

      // Step 2: fetch metadata for each message
      const emails = await Promise.all(
        messageStubs.map(async ({ id }) => {
          try {
            const msg = await gmail.users.messages.get({
              userId: "me",
              id,
              format: "metadata",
              metadataHeaders: ["From", "To", "Subject", "Date"],
            });
            const headers = msg.data.payload?.headers ?? [];
            return {
              id,
              from:    getHeader(headers, "From"),
              to:      getHeader(headers, "To"),
              subject: getHeader(headers, "Subject"),
              date:    getHeader(headers, "Date"),
              snippet: msg.data.snippet ?? "",
              labels:  msg.data.labelIds ?? [],
            };
          } catch (fetchErr) {
            warn(`Could not fetch message ${id}: ${fetchErr.message}`);
            return { id, error: fetchErr.message };
          }
        })
      );

      const result = {
        emails,
        total: emails.length,
        query,
      };
      log(`search_emails OK — found ${emails.length} message(s)`);
      return jsonResult(result);
    } catch (e) {
      err(`search_emails failed: ${e.message}`);
      return errorResult(`Search failed for query "${query}": ${e.message}`);
    }
  }
);

// ---------------------------------------------------------------------------
// Start server
// ---------------------------------------------------------------------------
async function main() {
  log("Starting email MCP server...");

  const transport = new StdioServerTransport();
  await server.connect(transport);

  log("Email MCP server connected via stdio. Waiting for requests.");
}

main().catch((e) => {
  err(`Fatal startup error: ${e.message}`);
  process.exit(1);
});
