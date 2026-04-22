/**
 * test_mcp.js
 * ===========
 * Standalone test for the email MCP server.
 * Spawns the server as a child process, sends JSON-RPC requests via stdin,
 * and reads responses from stdout.
 *
 * Usage:
 *   node test_mcp.js
 *
 * Set env vars before running (or rely on .env / shell export):
 *   GMAIL_CREDENTIALS=../../credentials.json
 *   GMAIL_TOKEN=../../token.json
 */

import { spawn } from "child_process";
import path from "path";
import { fileURLToPath } from "url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SERVER_PATH = path.join(__dirname, "index.js");

// ---------------------------------------------------------------------------
// Resolve credential paths — default to Silver Tier project root
// ---------------------------------------------------------------------------
const CREDS =
  process.env.GMAIL_CREDENTIALS ??
  "D:/Digital_FTEs/Silver Tier/credentials.json";
const TOKEN =
  process.env.GMAIL_TOKEN ??
  "D:/Digital_FTEs/Silver Tier/token.json";

// ---------------------------------------------------------------------------
// JSON-RPC helpers
// ---------------------------------------------------------------------------
let _idCounter = 1;
function makeRequest(method, params = {}) {
  return JSON.stringify({
    jsonrpc: "2.0",
    id: _idCounter++,
    method,
    params,
  });
}

// ---------------------------------------------------------------------------
// Run a batch of requests against the server process
// ---------------------------------------------------------------------------
async function runTests() {
  console.log("=".repeat(60));
  console.log("  Email MCP Server — Standalone Test");
  console.log("=".repeat(60));
  console.log(`  Server  : ${SERVER_PATH}`);
  console.log(`  Creds   : ${CREDS}`);
  console.log(`  Token   : ${TOKEN}`);
  console.log();

  const server = spawn("node", [SERVER_PATH], {
    env: {
      ...process.env,
      GMAIL_CREDENTIALS: CREDS,
      GMAIL_TOKEN: TOKEN,
    },
    stdio: ["pipe", "pipe", "pipe"],
  });

  const responses = [];
  let buffer = "";

  server.stdout.on("data", (chunk) => {
    buffer += chunk.toString();
    // MCP messages are newline-delimited JSON
    const lines = buffer.split("\n");
    buffer = lines.pop(); // keep incomplete line
    for (const line of lines) {
      if (line.trim()) {
        try {
          responses.push(JSON.parse(line));
        } catch {
          // non-JSON stdout line — ignore
        }
      }
    }
  });

  server.stderr.on("data", (chunk) => {
    // Server logs go to stderr — show them indented
    chunk
      .toString()
      .split("\n")
      .filter(Boolean)
      .forEach((l) => console.log(`  LOG: ${l}`));
  });

  server.on("error", (e) => {
    console.error(`  [ERROR] Failed to start server: ${e.message}`);
    process.exit(1);
  });

  // Give the server 1500ms to fully start
  await new Promise((r) => setTimeout(r, 1500));

  // ── MCP handshake (required before any tools calls) ───────────────────────
  // The MCP protocol requires an initialize → initialized exchange first.
  server.stdin.write(
    makeRequest("initialize", {
      protocolVersion: "2024-11-05",
      capabilities: {},
      clientInfo: { name: "test-client", version: "1.0.0" },
    }) + "\n"
  );
  await new Promise((r) => setTimeout(r, 1000));

  // Send initialized notification (no response expected)
  server.stdin.write(
    JSON.stringify({ jsonrpc: "2.0", method: "notifications/initialized" }) +
      "\n"
  );
  await new Promise((r) => setTimeout(r, 500));

  // ── TEST 1: tools/list ────────────────────────────────────────────────────
  console.log("TEST 1: tools/list");
  server.stdin.write(makeRequest("tools/list") + "\n");
  await new Promise((r) => setTimeout(r, 2000));

  const listResp = responses.find((r) => r.result?.tools);
  if (listResp) {
    const tools = listResp.result.tools.map((t) => t.name);
    const required = ["send_email", "draft_email", "search_emails"];
    const allPresent = required.every((t) => tools.includes(t));

    if (allPresent) {
      console.log("  PASS — All 3 tools found:", tools.join(", "));
    } else {
      const missing = required.filter((t) => !tools.includes(t));
      console.log(`  FAIL — Missing tools: ${missing.join(", ")}`);
      console.log(`  Found: ${tools.join(", ")}`);
    }
  } else {
    console.log("  FAIL — No tools/list response received.");
    console.log("  Raw responses:", JSON.stringify(responses, null, 2));
  }
  console.log();

  // ── TEST 2: draft_email ───────────────────────────────────────────────────
  console.log("TEST 2: draft_email (creates a real Gmail draft)");
  const draftRequest = makeRequest("tools/call", {
    name: "draft_email",
    arguments: {
      to: "test@example.com",
      subject: "[MCP TEST] Email MCP Server Draft",
      body:
        "This is a test draft created by the email MCP server test suite.\n" +
        "If you see this in Gmail Drafts, the server is working correctly.\n" +
        `Generated at: ${new Date().toISOString()}`,
    },
  });

  server.stdin.write(draftRequest + "\n");
  await new Promise((r) => setTimeout(r, 3000));

  const draftResp = responses.find(
    (r) =>
      r.result?.content?.[0]?.text?.includes("draftId") ||
      r.result?.content?.[0]?.text?.includes("Error")
  );

  if (draftResp) {
    const text = draftResp.result.content[0].text;
    if (draftResp.result.isError) {
      console.log("  RESULT (error):", text);
      console.log(
        "  This may be expected if Gmail credentials are not configured."
      );
    } else {
      const data = JSON.parse(text);
      if (data.success && data.draftId) {
        console.log("  PASS — Draft created!");
        console.log(`         draftId   : ${data.draftId}`);
        console.log(`         messageId : ${data.messageId}`);
        console.log(`         Check Gmail Drafts to verify.`);
      } else {
        console.log("  FAIL — Unexpected response:", data);
      }
    }
  } else {
    console.log(
      "  No draft_email response yet (server may be authenticating)."
    );
  }
  console.log();

  // ── TEST 3: search_emails ─────────────────────────────────────────────────
  console.log("TEST 3: search_emails (query: is:unread)");
  const searchRequest = makeRequest("tools/call", {
    name: "search_emails",
    arguments: {
      query: "is:unread",
      max_results: 3,
    },
  });

  server.stdin.write(searchRequest + "\n");
  await new Promise((r) => setTimeout(r, 3000));

  const searchResp = responses.find(
    (r, idx) =>
      idx > (responses.indexOf(draftResp) ?? 0) &&
      (r.result?.content?.[0]?.text?.includes("emails") ||
        r.result?.content?.[0]?.text?.includes("Error"))
  );

  if (searchResp) {
    const text = searchResp.result.content[0].text;
    if (searchResp.result.isError) {
      console.log("  RESULT (error):", text);
    } else {
      const data = JSON.parse(text);
      console.log(`  PASS — Found ${data.total} unread email(s).`);
      if (data.emails.length > 0) {
        data.emails.slice(0, 2).forEach((e, i) => {
          console.log(`         [${i + 1}] From: ${e.from}`);
          console.log(`              Subject: ${e.subject}`);
        });
      }
    }
  } else {
    console.log("  No search_emails response received yet.");
  }
  console.log();

  // ── Summary ───────────────────────────────────────────────────────────────
  console.log("=".repeat(60));
  console.log("  Tests complete.");
  console.log(
    "  If tests passed, run: claude mcp list-tools (after restart)"
  );
  console.log("=".repeat(60));

  server.stdin.end();
  server.kill();
  process.exit(0);
}

runTests().catch((e) => {
  console.error("Test runner error:", e);
  process.exit(1);
});
