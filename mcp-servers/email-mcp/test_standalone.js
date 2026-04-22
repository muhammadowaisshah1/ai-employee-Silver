/**
 * test_standalone.js
 * ==================
 * Minimal test: verify the MCP server starts and lists all 3 tools.
 * Includes the required MCP initialize handshake before tools/list.
 *
 * Usage:
 *   node test_standalone.js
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
    clientInfo: { name: "test-standalone", version: "1.0.0" },
  }));
  await new Promise((r) => setTimeout(r, 1000));

  server.stdin.write(notify("notifications/initialized"));
  await new Promise((r) => setTimeout(r, 500));

  // Request tools list
  server.stdin.write(req("tools/list"));
  await new Promise((r) => setTimeout(r, 2000));

  // Evaluate
  const listResp = responses.find((r) => r.result?.tools);
  if (!listResp) {
    console.error("FAIL — No tools/list response. Raw:", JSON.stringify(responses, null, 2));
    server.kill();
    process.exit(1);
  }

  const found = listResp.result.tools.map((t) => t.name);
  const required = ["send_email", "draft_email", "search_emails"];
  const missing = required.filter((t) => !found.includes(t));

  if (missing.length === 0) {
    console.log("PASS — tools/list returned all 3 tools:", found.join(", "));
  } else {
    console.error("FAIL — Missing tools:", missing.join(", "));
    console.error("       Found:", found.join(", "));
    server.kill();
    process.exit(1);
  }

  server.kill();
  process.exit(0);
}

run().catch((e) => { console.error("Error:", e.message); process.exit(1); });
