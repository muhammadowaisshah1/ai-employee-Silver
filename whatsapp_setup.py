"""
WhatsApp Web — First-Time Setup
================================
Opens a visible Chromium browser so you can scan the QR code.
Once authenticated, the session is saved to disk and future runs
(including headless ones) will skip the QR step automatically.

Usage:
    python whatsapp_setup.py
"""

import os
import sys
import time
from pathlib import Path
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout

load_dotenv()

SESSION_PATH = os.environ.get('WHATSAPP_SESSION_PATH')
if not SESSION_PATH:
    print('[ERROR] WHATSAPP_SESSION_PATH is not set in .env — exiting.')
    sys.exit(1)

session_dir = Path(SESSION_PATH)
session_dir.mkdir(parents=True, exist_ok=True)


def run_setup():
    print('=' * 60)
    print('  WhatsApp Web — First-Time Setup')
    print('=' * 60)
    print()
    print(f'  Session path: {session_dir.resolve()}')
    print()

    with sync_playwright() as p:
        # ---- Launch visible browser with persistent context ----
        print('[1/4] Launching Chromium (non-headless)...')
        browser = p.chromium.launch_persistent_context(
            str(session_dir),
            headless=False,
            user_agent=(
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/145.0.0.0 Safari/537.36'
            ),
            viewport={'width': 1280, 'height': 900},
        )
        page = browser.pages[0] if browser.pages else browser.new_page()

        # ---- Navigate to WhatsApp Web ----
        print('[2/4] Navigating to https://web.whatsapp.com ...')
        page.goto('https://web.whatsapp.com', timeout=120000, wait_until='domcontentloaded')

        # ---- Wait for QR scan + authentication ----
        print()
        print('  +---------------------------------------------+')
        print('  |  SCAN THE QR CODE WITH YOUR PHONE           |')
        print('  |                                              |')
        print('  |  1. Open WhatsApp on your phone              |')
        print('  |  2. Tap  Menu > Linked Devices               |')
        print('  |  3. Tap  "Link a Device"                     |')
        print('  |  4. Point your phone camera at the QR code   |')
        print('  |                                              |')
        print('  |  Waiting up to 3 minutes...                  |')
        print('  +---------------------------------------------+')
        print()

        # Multiple selectors — WhatsApp changes DOM frequently
        CHAT_SELECTORS = [
            '#pane-side',
            '[data-testid="chat-list"]',
            '[data-testid="chatlist-header"]',
            'div[aria-label="Chat list"]',
            'div[role="grid"]',
            '[data-testid="default-user"]',
        ]
        combined = ', '.join(CHAT_SELECTORS)

        logged_in = False
        try:
            page.wait_for_selector(combined, timeout=180000)
            logged_in = True
        except PlaywrightTimeout:
            # Last resort: check if page URL changed away from QR screen
            if 'web.whatsapp.com' in page.url:
                # Try a broad check — any side panel content
                try:
                    page.wait_for_function(
                        'document.querySelectorAll("span[title]").length > 3',
                        timeout=10000,
                    )
                    logged_in = True
                except PlaywrightTimeout:
                    pass

        if not logged_in:
            print('[ERROR] Timed out waiting for login.')
            print('        The QR code may have expired. Run this script again.')
            print()
            # Dump page info for debugging
            print('[DEBUG] Current URL:', page.url)
            print('[DEBUG] Page title:', page.title())
            testids = page.evaluate(
                '() => [...document.querySelectorAll("[data-testid]")]'
                '.map(e => e.getAttribute("data-testid"))'
                '.filter((v,i,a) => a.indexOf(v) === i).slice(0, 30)'
            )
            print('[DEBUG] data-testid values found:', testids)
            browser.close()
            sys.exit(1)

        print('[3/4] Logged in! Chat list detected.')
        print('      Waiting 5 seconds for session data to sync...')
        time.sleep(5)

        # ---- Verify session files were written ----
        browser.close()

        print('[4/4] Browser closed. Verifying saved session…')
        print()

        session_files = list(session_dir.iterdir())
        if session_files:
            print(f'  Session saved successfully!')
            print(f'  Location : {session_dir.resolve()}')
            print(f'  Files    : {len(session_files)} items')
            print()
            print('  +---------------------------------------------+')
            print('  |  SETUP COMPLETE                              |')
            print('  |                                              |')
            print('  |  You can now run whatsapp_watcher.py         |')
            print('  |  Future runs will connect automatically -    |')
            print('  |  no QR code needed.                          |')
            print('  +---------------------------------------------+')
        else:
            print('  [WARNING] Session directory is empty.')
            print('  The login may not have persisted. Try again.')
            sys.exit(1)


if __name__ == '__main__':
    run_setup()
