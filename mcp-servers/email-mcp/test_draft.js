/**
 * test_draft.js
 * =============
 * Test draft_email tool: creates a real Gmail draft and prints the draft ID.
 * Includes the required MCP initialize handshake.
 *
 * Usage:
 *   node test_draft.js
 */

import { spawn } from "child_process";
import path from "path";
import { fileURLToPath } from "url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(__dirname, "index.js");

const CREDS = process.env.GMAIL_CREDENTIALS ?? "D:/Digital_FTEs/Silver Tier/credentials.json";
const TOKEN = process.env.GMAIL_TOKEN       ?? "D:/Digital_FTEs/Silver Tier/token.json";

let id = 1;
const req = (method, params = {}) =>
  JSON.stringify({ jsonrpc: "2.0", id: id++, method, params }) + "\n";
const notify = (method, params = {}) =>
  JSON.stringify({ jsonrpc: "2.0", method, params }) + "\n";

async function run() {
  console.log("=".repeat(60));
  console.log("  test_draft.js — Gmail Draft Creation Test");
  console.log("=".repeat(60));

  const server = spawn("node", [SERVER], {
    env: { ...process.env, GMAIL_CREDENTIALS: CREDS, GMAIL_TOKEN: TOKEN },
    stdio: ["pipe", "pipe", "pipe"],
  });

  let buf = "";
  const responses = [];

  server.stdout.on("data", (chunk) => {
    buf += chunk.toString();
    const lines = buf.split("\n");
    buf = lines.pop();
    for (const line of lines) {
      if (line.trim()) {
        try { responses.push(JSON.parse(line)); } catch {}
      }
    }
  });

  server.stderr.on("data", (chunk) => {
    chunk.toString().split("\n").filter(Boolean)
      .forEach((l) => console.log(`  LOG: ${l}`));
  });

  // Wait for server to fully start
  await new Promise((r) => setTimeout(r, 1500));

  // MCP handshake
  server.stdin.write(req("initialize", {
    protocolVersion: "2024-11-05",
    capabilities: {},
    clientInfo: { name: "test-draft", version: "1.0.0" },
  }));
  await new Promise((r) => setTimeout(r, 1000));

  server.stdin.write(notify("notifications/initialized"));
  await new Promise((r) => setTimeout(r, 500));

  // Send draft_email request
  console.log("\nSending draft_email request...\n");
  server.stdin.write(req("tools/call", {
    name: "draft_email",
    arguments: {
      to: "myself@mydomain.com",
      subject: "MCP Test Draft - Do Not Send",
      body: [
        "This is a test draft created by the email MCP server.",
        "This should appear in your Gmail drafts folder.",
        "",
        `Generated at: ${new Date().toISOString()}`,
      ].join("\n"),
    },
  }));

  await new Promise((r) => setTimeout(r, 4000));

  // Find response
  const resp = responses.find(
    (r) => r.result?.content?.[0]?.text
  );

  if (!resp) {
    console.error("FAIL — No response received.");
    console.error("Raw responses:", JSON.stringify(responses, null, 2));
    server.kill();
    process.exit(1);
  }

  const text = resp.result.content[0].text;

  if (resp.result.isError) {
    console.error("FAIL — Server returned error:");
    console.error("  ", text);
    server.kill();
    process.exit(1);
  }

  let data;
  try {
    data = JSON.parse(text);
  } catch {
    console.error("FAIL — Could not parse response JSON:", text);
    server.kill();
    process.exit(1);
  }

  if (data.success && data.draftId) {
    console.log("PASS — Draft created successfully!");
    console.log("=".repeat(60));
    console.log(`  Draft ID   : ${data.draftId}`);
    console.log(`  Message ID : ${data.messageId}`);
    console.log(`  To         : ${data.to}`);
    console.log(`  Subject    : ${data.subject}`);
    console.log("=".repeat(60));
    console.log("\n  Check Gmail Drafts to confirm.");
    console.log("  The draft will be saved as: 'MCP Test Draft - Do Not Send'");
  } else {
    console.error("FAIL — Unexpected response:", data);
    server.kill();
    process.exit(1);
  }

  server.kill();
  process.exit(0);
}

run().catch((e) => { console.error("Error:", e.message); process.exit(1); });
