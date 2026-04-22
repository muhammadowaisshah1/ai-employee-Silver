"""
LinkedIn — First-Time Setup
============================
Opens a visible Chromium browser so you can log in to LinkedIn once.
The session cookies are saved to disk; future runs of linkedin_watcher.py
and linkedin_poster.py will connect automatically (no login needed).

Usage:
    python linkedin_setup.py
"""

import os
import sys
import time
from pathlib import Path
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout

load_dotenv()

SESSION_PATH = os.environ.get('LINKEDIN_SESSION_PATH')
if not SESSION_PATH:
    print('[ERROR] LINKEDIN_SESSION_PATH is not set in .env — exiting.')
    sys.exit(1)

session_dir = Path(SESSION_PATH)
session_dir.mkdir(parents=True, exist_ok=True)

FEED_SELECTORS = [
    '[data-test-id="feed-container"]',
    '.feed-shared-update-v2',
    '#voyager-feed',
    '.scaffold-layout__main',
    'main[aria-label]',
    '.global-nav__me',
]
COMBINED = ', '.join(FEED_SELECTORS)


def run_setup():
    print('=' * 60)
    print('  LinkedIn — First-Time Setup')
    print('=' * 60)
    print()
    print(f'  Session path: {session_dir.resolve()}')
    print()

    with sync_playwright() as p:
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

        print('[2/4] Navigating to https://www.linkedin.com/login ...')
        page.goto('https://www.linkedin.com/login', timeout=120000, wait_until='domcontentloaded')

        print()
        print('  +---------------------------------------------+')
        print('  |  LOG IN TO LINKEDIN IN THE BROWSER          |')
        print('  |                                              |')
        print('  |  1. Enter your email and password            |')
        print('  |  2. Complete any 2FA / captcha if prompted   |')
        print('  |  3. Wait until your feed loads               |')
        print('  |                                              |')
        print('  |  Waiting up to 5 minutes...                  |')
        print('  +---------------------------------------------+')
        print()

        logged_in = False
        try:
            page.wait_for_selector(COMBINED, timeout=300_000)
            logged_in = True
        except PlaywrightTimeout:
            # Last resort: check if we're on any logged-in URL
            if '/feed' in page.url or '/in/' in page.url:
                logged_in = True

        if not logged_in:
            print('[ERROR] Timed out waiting for login.')
            print('[DEBUG] Current URL:', page.url)
            print('[DEBUG] Page title:', page.title())
            browser.close()
            sys.exit(1)

        print('[3/4] Logged in! Feed detected.')
        print('      Waiting 5 seconds for session cookies to save...')
        time.sleep(5)

        browser.close()

        print('[4/4] Browser closed. Verifying saved session...')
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
            print('  |  You can now run:                            |')
            print('  |    python linkedin_watcher.py                |')
            print('  |    python linkedin_poster.py                 |')
            print('  +---------------------------------------------+')
        else:
            print('  [WARNING] Session directory is empty — try again.')
            sys.exit(1)


if __name__ == '__main__':
    run_setup()
