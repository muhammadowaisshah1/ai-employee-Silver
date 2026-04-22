/**
 * gmail_auth.js
 * =============
 * One-time OAuth2 flow to generate / refresh token.json with the correct
 * Gmail scopes for the email MCP server.
 *
 * Scopes requested:
 *   - gmail.readonly  → search_emails
 *   - gmail.compose   → draft_email
 *   - gmail.send      → send_email
 *
 * Usage:
 *   node gmail_auth.js
 *
 * It will open a browser (or print a URL) for you to approve access,
 * then save a new token.json at the path in GMAIL_TOKEN (or default).
 */

import { OAuth2Client } from "google-auth-library";
import fs from "fs";
import path from "path";
import http from "http";
import { exec } from "child_process";
import { fileURLToPath } from "url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

// ---------------------------------------------------------------------------
// Paths — prefer env vars, fall back to Silver Tier project root
// ---------------------------------------------------------------------------
const CREDS_PATH =
  process.env.GMAIL_CREDENTIALS ??
  "D:/Digital_FTEs/Silver Tier/credentials.json";

const TOKEN_PATH =
  process.env.GMAIL_TOKEN ??
  "D:/Digital_FTEs/Silver Tier/token.json";

// ---------------------------------------------------------------------------
// Scopes — must cover all three MCP tools
// ---------------------------------------------------------------------------
const SCOPES = [
  "https://www.googleapis.com/auth/gmail.readonly",
  "https://www.googleapis.com/auth/gmail.compose",
  "https://www.googleapis.com/auth/gmail.send",
];

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------
function loadJson(filePath, label) {
  const resolved = path.resolve(filePath);
  if (!fs.existsSync(resolved)) {
    console.error(`ERROR: ${label} not found at: ${resolved}`);
    process.exit(1);
  }
  return JSON.parse(fs.readFileSync(resolved, "utf8"));
}

function openBrowser(url) {
  // Try to open on Windows / macOS / Linux
  const cmd =
    process.platform === "win32"
      ? `start "" "${url}"`
      : process.platform === "darwin"
      ? `open "${url}"`
      : `xdg-open "${url}"`;
  exec(cmd, (err) => {
    if (err) {
      // Silently ignore — URL already printed to console
    }
  });
}

// ---------------------------------------------------------------------------
// Main auth flow
// ---------------------------------------------------------------------------
async function main() {
  console.log("=".repeat(60));
  console.log("  Gmail OAuth2 — Token Generator");
  console.log("=".repeat(60));
  console.log(`  Credentials : ${path.resolve(CREDS_PATH)}`);
  console.log(`  Token out   : ${path.resolve(TOKEN_PATH)}`);
  console.log(`  Scopes      :`);
  SCOPES.forEach((s) => console.log(`    - ${s}`));
  console.log();

  const creds = loadJson(CREDS_PATH, "credentials.json");
  const { client_id, client_secret, redirect_uris } =
    creds.installed ?? creds.web;

  // Use a localhost redirect for the desktop flow.
  // credentials.json registers "http://localhost" — for installed apps
  // Google accepts any http://localhost:PORT per RFC 8252.
  const REDIRECT = "http://localhost:3000";

  const oauth2 = new OAuth2Client(client_id, client_secret, REDIRECT);

  // Build the consent URL
  const authUrl = oauth2.generateAuthUrl({
    access_type: "offline",
    scope: SCOPES,
    prompt: "consent", // force refresh_token to be returned even if previously authorized
  });

  console.log("Step 1: Opening browser for Google consent...");
  console.log();
  console.log("  If the browser does not open automatically, paste this URL:");
  console.log(`  ${authUrl}`);
  console.log();

  openBrowser(authUrl);

  // Start a local HTTP server to capture the redirect
  const code = await new Promise((resolve, reject) => {
    const server = http.createServer((req, res) => {
      const url = new URL(req.url, "http://localhost:3000");
      const code = url.searchParams.get("code");
      const error = url.searchParams.get("error");

      if (error) {
        res.writeHead(400, { "Content-Type": "text/html" });
        res.end(
          `<h2>Auth failed: ${error}</h2><p>You can close this tab.</p>`
        );
        server.close();
        reject(new Error(`OAuth error: ${error}`));
        return;
      }

      if (code) {
        res.writeHead(200, { "Content-Type": "text/html" });
        res.end(
          `<h2>Success!</h2>
           <p>Authorization granted. You can close this tab.</p>
           <p><strong>Token saved.</strong> The MCP server is ready.</p>`
        );
        server.close();
        resolve(code);
      }
    });

    server.listen(3000, "localhost", () => {
      console.log("Step 2: Waiting for browser redirect to localhost:3000...");
    });

    server.on("error", (e) => {
      reject(new Error(`Local server error: ${e.message}`));
    });

    // Timeout after 5 minutes
    setTimeout(() => {
      server.close();
      reject(new Error("Timed out waiting for OAuth redirect (5 minutes)."));
    }, 5 * 60 * 1000);
  });

  console.log();
  console.log("Step 3: Exchanging code for tokens...");

  const { tokens } = await oauth2.getToken(code);
  oauth2.setCredentials(tokens);

  // Save token
  const resolved = path.resolve(TOKEN_PATH);
  fs.writeFileSync(resolved, JSON.stringify(tokens, null, 2));

  console.log();
  console.log("=".repeat(60));
  console.log("  SUCCESS — token.json saved!");
  console.log(`  Path: ${resolved}`);
  console.log();
  console.log("  Scopes granted:");
  if (tokens.scope) {
    tokens.scope.split(" ").forEach((s) => console.log(`    - ${s}`));
  }
  console.log();
  console.log("  Next steps:");
  console.log("    1. Run: node test_mcp.js");
  console.log("    2. Restart Claude Code to reload the MCP server");
  console.log("    3. Run: claude mcp list-tools");
  console.log("=".repeat(60));
}

main().catch((e) => {
  console.error("Auth error:", e.message);
  process.exit(1);
});
