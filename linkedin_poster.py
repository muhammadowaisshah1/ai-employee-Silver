"""
LinkedIn Auto-Poster
=====================
Reads draft posts from To_Post/linkedin_drafts.md, publishes them
to LinkedIn via Playwright, and logs results to Logs/linkedin_posts.json.

Supports DRY_RUN mode (LINKEDIN_DRY_RUN=true in .env) to preview
posts without actually publishing.

Usage:
    python linkedin_poster.py                # uses LINKEDIN_DRY_RUN from .env
    python linkedin_poster.py --dry-run      # force dry-run regardless of .env
    python linkedin_poster.py --live         # force live posting
"""

import os
import re
import sys
import json
import logging
import logging.handlers
import argparse
import time
from pathlib import Path
from datetime import datetime

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
from dotenv import load_dotenv

load_dotenv()

# --- Constants (resolved from env so PM2 cwd changes don't break paths) ---
_VAULT = Path(os.getenv('VAULT_PATH', './AI_Employee_Vault'))
DRAFTS_FILE = _VAULT / 'To_Post' / 'linkedin_drafts.md'
POSTS_LOG   = _VAULT / 'Logs' / 'linkedin_posts.json'

# Selectors for LinkedIn's post creation flow
FEED_SELECTORS = [
    '[data-test-id="feed-container"]',
    '.feed-shared-update-v2',
    '#voyager-feed',
    '.scaffold-layout__main',
    'main[aria-label]',
    '.global-nav__me',
]
FEED_SELECTOR_COMBINED = ', '.join(FEED_SELECTORS)


def setup_logging() -> None:
    log_dir = _VAULT / 'Logs'
    log_dir.mkdir(parents=True, exist_ok=True)

    fmt = logging.Formatter('%(asctime)s | %(levelname)-8s | %(name)s | %(message)s')

    file_handler = logging.handlers.RotatingFileHandler(
        log_dir / 'linkedin_poster.log',
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding='utf-8',
    )
    file_handler.setFormatter(fmt)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(fmt)

    logging.basicConfig(level=logging.INFO, handlers=[file_handler, console_handler])


class LinkedInPoster:
    """Reads drafts from markdown, posts to LinkedIn, logs results."""

    def __init__(self, session_path: str, email: str = '', password: str = '',
                 dry_run: bool = True):
        self.session_path = Path(session_path)
        self.email = email
        self.password = password
        self.dry_run = dry_run
        self.drafts_file = Path(DRAFTS_FILE)
        self.posts_log = Path(POSTS_LOG)
        self.logger = logging.getLogger('LinkedInPoster')
        self._playwright = None
        self._browser = None
        self._page = None

        self._ensure_dirs()

    def _ensure_dirs(self) -> None:
        self.session_path.mkdir(parents=True, exist_ok=True)
        self.drafts_file.parent.mkdir(parents=True, exist_ok=True)
        self.posts_log.parent.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Draft parsing
    # ------------------------------------------------------------------

    def parse_drafts(self) -> list[dict]:
        """Parse linkedin_drafts.md into a list of post dicts.

        Expected format:
        ---
        ## Post: Title Here
        status: draft | scheduled
        scheduled: 2026-02-24 09:00     (optional)
        audience: target audience note   (optional)
        ---
        Post body content goes here.
        """
        if not self.drafts_file.exists():
            self.logger.warning(f'Drafts file not found: {self.drafts_file}')
            return []

        content = self.drafts_file.read_text(encoding='utf-8')

        # Split into blocks by "## Post:" headers
        blocks = re.split(r'^---\s*$', content, flags=re.MULTILINE)

        now = datetime.now()
        drafts = []
        i = 0
        while i < len(blocks):
            block = blocks[i].strip()

            # Look for a header block: starts with "## Post:"
            match = re.match(r'^## Post:\s*(.+)', block)
            if not match:
                i += 1
                continue

            title = match.group(1).strip()

            # Parse key: value metadata lines in the header block
            meta = {}
            for line in block.splitlines()[1:]:
                line = line.strip()
                if ':' in line and not line.startswith('#'):
                    key, val = line.split(':', 1)
                    meta[key.strip().lower()] = val.strip()

            status = meta.get('status', '').lower()

            # The body is the NEXT block (between this --- and the next ---)
            body = blocks[i + 1].strip() if (i + 1) < len(blocks) else ''
            i += 2  # skip past header block + body block

            # Only pick up draft or scheduled posts
            if status not in ('draft', 'scheduled'):
                self.logger.debug(f'Skipping "{title}" (status: {status})')
                continue

            # For scheduled posts, check if the time has arrived
            if status == 'scheduled' and meta.get('scheduled'):
                try:
                    scheduled_time = datetime.strptime(meta['scheduled'], '%Y-%m-%d %H:%M')
                    if scheduled_time > now:
                        self.logger.info(
                            f'Skipping "{title}" (scheduled for {meta["scheduled"]}, not yet due)'
                        )
                        continue
                except ValueError:
                    self.logger.warning(
                        f'Invalid scheduled time for "{title}": {meta["scheduled"]}'
                    )

            if not body:
                self.logger.warning(f'Skipping "{title}" (empty body)')
                continue

            drafts.append({
                'title': title,
                'body': body,
                'status': status,
                'scheduled': meta.get('scheduled', ''),
                'audience': meta.get('audience', ''),
            })

        self.logger.info(f'Found {len(drafts)} draft(s) ready to post.')
        return drafts

    # ------------------------------------------------------------------
    # Browser management
    # ------------------------------------------------------------------

    def _launch_browser(self) -> None:
        self.logger.info('Launching Chromium...')
        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.launch_persistent_context(
            str(self.session_path),
            headless=False,
            user_agent=(
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/145.0.0.0 Safari/537.36'
            ),
            viewport={'width': 1280, 'height': 900},
        )
        self._page = self._browser.pages[0] if self._browser.pages else self._browser.new_page()

    def _login_if_needed(self) -> bool:
        current_url = self._page.url

        if 'linkedin.com/feed' in current_url:
            return True

        if 'linkedin.com' not in current_url:
            self._page.goto('https://www.linkedin.com/feed/', timeout=60000)

        # Check if already logged in
        try:
            self._page.wait_for_selector(FEED_SELECTOR_COMBINED, timeout=15000)
            self.logger.info('Already logged in via saved session.')
            return True
        except PlaywrightTimeout:
            pass

        # Need to login
        try:
            self._page.goto('https://www.linkedin.com/login', timeout=30000)
            self._page.wait_for_selector(
                'input#username, input[name="session_key"]',
                timeout=15000,
            )
        except PlaywrightTimeout:
            self.logger.error('Cannot find LinkedIn login form.')
            return False

        if not self.email or not self.password:
            self.logger.error('Login required but credentials not set in .env')
            return False

        self.logger.info(f'Logging in as {self.email}...')
        try:
            email_input = self._page.query_selector('input#username, input[name="session_key"]')
            if email_input:
                email_input.fill(self.email)

            pass_input = self._page.query_selector('input#password, input[name="session_password"]')
            if pass_input:
                pass_input.fill(self.password)

            submit_btn = self._page.query_selector(
                'button[type="submit"], button[data-litms-control-urn*="login-submit"]'
            )
            if submit_btn:
                submit_btn.click()

            self._page.wait_for_selector(FEED_SELECTOR_COMBINED, timeout=30000)
            self.logger.info('Login successful.')
            return True
        except PlaywrightTimeout:
            self.logger.error('Login failed. May require CAPTCHA or manual verification.')
            return False

    def _close_browser(self) -> None:
        try:
            if self._browser:
                self._browser.close()
            if self._playwright:
                self._playwright.stop()
        except Exception as exc:
            self.logger.warning(f'Error closing browser: {exc}')
        finally:
            self._browser = None
            self._playwright = None
            self._page = None

    # ------------------------------------------------------------------
    # Posting
    # ------------------------------------------------------------------

    def _post_to_linkedin(self, body: str) -> str | None:
        """Create a new post on LinkedIn. Returns the post URL or None on failure."""
        try:
            # Make sure we're on the feed page
            if 'linkedin.com/feed' not in self._page.url:
                self._page.goto('https://www.linkedin.com/feed/', timeout=30000)
                self._page.wait_for_selector(FEED_SELECTOR_COMBINED, timeout=15000)

            # Click "Start a post" button
            start_post_btn = self._page.query_selector(
                'button.share-box-feed-entry__trigger, '
                '[data-test-id="share-box-feed-entry__trigger"], '
                'button[aria-label*="Start a post"], '
                'button[aria-label*="start a post"], '
                '.share-box-feed-entry__trigger'
            )
            if not start_post_btn:
                self.logger.error('Could not find "Start a post" button.')
                return None

            start_post_btn.click()
            self._page.wait_for_timeout(2000)

            # Find the post editor and type content
            editor = self._page.query_selector(
                '.ql-editor[data-placeholder], '
                'div[role="textbox"][aria-label*="post"], '
                'div[role="textbox"][contenteditable="true"], '
                '.share-creation-state__text-editor div[role="textbox"]'
            )
            if not editor:
                self.logger.error('Could not find post editor.')
                # Try pressing Escape to close the modal
                self._page.keyboard.press('Escape')
                return None

            editor.click()
            # Type with small delay to appear human-like
            self._page.keyboard.type(body, delay=20)
            self._page.wait_for_timeout(1000)

            # Click the Post button
            post_btn = self._page.query_selector(
                'button.share-actions__primary-action, '
                'button[data-test-id="share-actions__primary-action"], '
                'button:has-text("Post")'
            )
            if not post_btn:
                self.logger.error('Could not find Post button.')
                self._page.keyboard.press('Escape')
                return None

            post_btn.click()
            self.logger.info('Post button clicked, waiting for confirmation...')

            # Wait for the modal to close (post submitted)
            self._page.wait_for_timeout(5000)

            # Try to get the post URL from the feed
            post_url = self._extract_latest_post_url()
            return post_url or 'https://www.linkedin.com/feed/ (URL not captured)'

        except PlaywrightTimeout:
            self.logger.error('Timeout during posting flow.')
            return None
        except Exception as exc:
            self.logger.error(f'Error posting: {exc}')
            return None

    def _extract_latest_post_url(self) -> str | None:
        """Try to extract the URL of the most recent post from the feed."""
        try:
            self._page.goto('https://www.linkedin.com/feed/', timeout=30000)
            self._page.wait_for_timeout(3000)

            # Find the first post's activity link
            first_post = self._page.query_selector(
                'a[data-test-id="feed-shared-update-v2__permalink"], '
                'a[href*="/feed/update/"], '
                '.feed-shared-update-v2 a[href*="activity"]'
            )
            if first_post:
                href = first_post.get_attribute('href')
                if href:
                    if href.startswith('/'):
                        return f'https://www.linkedin.com{href}'
                    return href
        except Exception:
            pass
        return None

    # ------------------------------------------------------------------
    # Post log
    # ------------------------------------------------------------------

    def _load_post_log(self) -> list[dict]:
        if self.posts_log.exists():
            try:
                with self.posts_log.open('r', encoding='utf-8') as f:
                    return json.load(f)
            except (json.JSONDecodeError, OSError):
                return []
        return []

    def _save_post_log(self, log: list[dict]) -> None:
        try:
            with self.posts_log.open('w', encoding='utf-8') as f:
                json.dump(log, f, indent=2, ensure_ascii=False)
        except OSError as exc:
            self.logger.error(f'Failed to save post log: {exc}')

    def _log_post(self, title: str, body: str, post_url: str | None,
                  status: str, dry_run: bool) -> None:
        log = self._load_post_log()
        log.append({
            'title': title,
            'body': body[:200] + ('...' if len(body) > 200 else ''),
            'post_url': post_url,
            'status': status,
            'dry_run': dry_run,
            'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        })
        self._save_post_log(log)

    # ------------------------------------------------------------------
    # Mark draft as posted in the markdown file
    # ------------------------------------------------------------------

    def _mark_draft_posted(self, title: str) -> None:
        """Change status: draft/scheduled -> status: posted in the drafts file."""
        if not self.drafts_file.exists():
            return
        content = self.drafts_file.read_text(encoding='utf-8')
        # Find this specific post's status line (handles both draft and scheduled)
        pattern = rf'(## Post:\s*{re.escape(title)}\nstatus:\s*)(?:draft|scheduled)'
        updated = re.sub(pattern, r'\1posted', content)
        if updated != content:
            self.drafts_file.write_text(updated, encoding='utf-8')
            self.logger.info(f'Marked "{title}" as posted in drafts file.')

    # ------------------------------------------------------------------
    # Main run
    # ------------------------------------------------------------------

    def run(self) -> None:
        drafts = self.parse_drafts()
        if not drafts:
            self.logger.info('No drafts to post. Add posts to To_Post/linkedin_drafts.md')
            return

        if self.dry_run:
            self.logger.info('=== DRY RUN MODE === (no posts will be published)')
            print()
            for i, draft in enumerate(drafts, 1):
                print(f'  --- Draft {i}/{len(drafts)} ---')
                print(f'  Title:     {draft["title"]}')
                print(f'  Status:    {draft["status"]}')
                if draft.get('scheduled'):
                    print(f'  Scheduled: {draft["scheduled"]}')
                if draft.get('audience'):
                    print(f'  Audience:  {draft["audience"]}')
                print(f'  Body ({len(draft["body"])} chars):')
                for line in draft['body'].split('\n'):
                    safe_line = line.encode('ascii', errors='replace').decode('ascii')
                    print(f'    | {safe_line}')
                print()

                self._log_post(
                    title=draft['title'],
                    body=draft['body'],
                    post_url=None,
                    status='dry_run',
                    dry_run=True,
                )

            self.logger.info(
                f'Dry run complete. {len(drafts)} post(s) previewed. '
                'Set LINKEDIN_DRY_RUN=false or use --live to post for real.'
            )
            return

        # --- Live posting ---
        self.logger.info(f'LIVE MODE: Will post {len(drafts)} draft(s) to LinkedIn.')

        try:
            self._launch_browser()

            if not self._login_if_needed():
                self.logger.error('Cannot login. Aborting.')
                return

            for i, draft in enumerate(drafts, 1):
                self.logger.info(f'Posting {i}/{len(drafts)}: "{draft["title"]}"')

                post_url = self._post_to_linkedin(draft['body'])

                if post_url:
                    self.logger.info(f'Posted successfully: {post_url}')
                    self._log_post(
                        title=draft['title'],
                        body=draft['body'],
                        post_url=post_url,
                        status='posted',
                        dry_run=False,
                    )
                    self._mark_draft_posted(draft['title'])
                else:
                    self.logger.error(f'Failed to post: "{draft["title"]}"')
                    self._log_post(
                        title=draft['title'],
                        body=draft['body'],
                        post_url=None,
                        status='failed',
                        dry_run=False,
                    )

                # Wait between posts to avoid rate limiting
                if i < len(drafts):
                    self.logger.info('Waiting 30 seconds before next post...')
                    time.sleep(30)

        finally:
            self._close_browser()

        self.logger.info('All done.')


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    setup_logging()
    logger = logging.getLogger('main')

    parser = argparse.ArgumentParser(description='LinkedIn Auto-Poster')
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument('--dry-run', action='store_true', help='Preview posts without publishing')
    mode_group.add_argument('--live', action='store_true', help='Actually post to LinkedIn')
    args = parser.parse_args()

    session_path = os.environ.get('LINKEDIN_SESSION_PATH')
    li_email = os.environ.get('LINKEDIN_EMAIL', '')
    li_password = os.environ.get('LINKEDIN_PASSWORD', '')

    # Determine dry-run mode: CLI flag > .env value > default (true)
    if args.dry_run:
        dry_run = True
    elif args.live:
        dry_run = False
    else:
        dry_run = os.environ.get('LINKEDIN_DRY_RUN', 'true').lower() in ('true', '1', 'yes')

    if not session_path:
        logger.critical('LINKEDIN_SESSION_PATH is not set. Exiting.')
        raise SystemExit(1)

    logger.info('LinkedIn Poster starting...')
    logger.info(f'Session path: {session_path}')
    logger.info(f'Dry run:      {dry_run}')
    logger.info(f'Drafts file:  {DRAFTS_FILE}')

    poster = LinkedInPoster(
        session_path=session_path,
        email=li_email,
        password=li_password,
        dry_run=dry_run,
    )
    poster.run()
