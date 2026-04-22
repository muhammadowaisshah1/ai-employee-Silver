import os
import json
import logging
import logging.handlers
from pathlib import Path
from datetime import datetime

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
from base_watcher import BaseWatcher

# --- Constants ---
PROCESSED_LOG = 'Logs/processed_linkedin.json'

# Multiple selectors for LinkedIn feed/nav detection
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
    """Configure root logger with rotating file handler and console output."""
    log_dir = Path('Logs')
    log_dir.mkdir(exist_ok=True)

    fmt = logging.Formatter('%(asctime)s | %(levelname)-8s | %(name)s | %(message)s')

    file_handler = logging.handlers.RotatingFileHandler(
        log_dir / 'linkedin_watcher.log',
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding='utf-8',
    )
    file_handler.setFormatter(fmt)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(fmt)

    logging.basicConfig(level=logging.INFO, handlers=[file_handler, console_handler])


class LinkedInWatcher(BaseWatcher):
    """Watches LinkedIn for new connection requests and messages."""

    def __init__(self, vault_path: str, session_path: str,
                 email: str = '', password: str = ''):
        super().__init__(vault_path, check_interval=300)
        self.session_path = Path(session_path)
        self.email = email
        self.password = password
        self.processed_log = Path(PROCESSED_LOG)
        self._processed_ids: set[str] = set()
        self._playwright = None
        self._browser = None
        self._page = None

        self._ensure_dirs()
        self._load_processed_ids()

    # ------------------------------------------------------------------
    # Setup helpers
    # ------------------------------------------------------------------

    def _ensure_dirs(self) -> None:
        self.needs_action.mkdir(parents=True, exist_ok=True)
        self.session_path.mkdir(parents=True, exist_ok=True)
        self.processed_log.parent.mkdir(parents=True, exist_ok=True)

    def _load_processed_ids(self) -> None:
        if self.processed_log.exists():
            try:
                with self.processed_log.open('r', encoding='utf-8') as f:
                    self._processed_ids = set(json.load(f))
                self.logger.info(f'Loaded {len(self._processed_ids)} processed LinkedIn IDs.')
            except (json.JSONDecodeError, OSError) as exc:
                self.logger.warning(f'Could not load processed IDs: {exc}')
                self._processed_ids = set()

    def _save_processed_ids(self) -> None:
        try:
            with self.processed_log.open('w', encoding='utf-8') as f:
                json.dump(list(self._processed_ids), f, indent=2)
        except OSError as exc:
            self.logger.error(f'Failed to save processed IDs: {exc}')

    # ------------------------------------------------------------------
    # Browser management
    # ------------------------------------------------------------------

    def _ensure_browser(self) -> None:
        if self._browser is not None:
            return

        self.logger.info('Launching Chromium with persistent context...')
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
        """Check if we're on the login page and authenticate if needed."""
        current_url = self._page.url

        # Already on LinkedIn feed
        if 'linkedin.com/feed' in current_url or 'linkedin.com/mynetwork' in current_url:
            return True

        # Navigate to LinkedIn
        if 'linkedin.com' not in current_url:
            self.logger.info('Navigating to LinkedIn...')
            self._page.goto('https://www.linkedin.com/feed/', timeout=60000)

        # Check if login is required
        try:
            self._page.wait_for_selector(FEED_SELECTOR_COMBINED, timeout=15000)
            self.logger.info('Already logged in via saved session.')
            return True
        except PlaywrightTimeout:
            pass

        # Check for login form
        login_form = self._page.query_selector('input#username, input[name="session_key"]')
        if not login_form:
            # Maybe a different login page variant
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
            self.logger.error(
                'LinkedIn login required but LINKEDIN_EMAIL / LINKEDIN_PASSWORD not set. '
                'Update your .env file.'
            )
            return False

        self.logger.info(f'Logging in as {self.email}...')
        try:
            # Fill email
            email_input = self._page.query_selector('input#username, input[name="session_key"]')
            if email_input:
                email_input.fill(self.email)

            # Fill password
            pass_input = self._page.query_selector('input#password, input[name="session_password"]')
            if pass_input:
                pass_input.fill(self.password)

            # Click sign in
            submit_btn = self._page.query_selector(
                'button[type="submit"], button[data-litms-control-urn*="login-submit"]'
            )
            if submit_btn:
                submit_btn.click()

            # Wait for feed to load after login
            self._page.wait_for_selector(FEED_SELECTOR_COMBINED, timeout=30000)
            self.logger.info('Login successful.')
            return True

        except PlaywrightTimeout:
            self.logger.error(
                'Login timed out. LinkedIn may require CAPTCHA or verification. '
                'Try running linkedin_setup.py manually first.'
            )
            return False
        except Exception as exc:
            self.logger.error(f'Login error: {exc}')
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
    # Scrapers
    # ------------------------------------------------------------------

    def _check_connection_requests(self) -> list:
        """Check the My Network page for pending connection requests."""
        items = []
        try:
            self._page.goto('https://www.linkedin.com/mynetwork/invitation-manager/', timeout=30000)
            self._page.wait_for_load_state('domcontentloaded')
            self._page.wait_for_timeout(3000)

            # Find invitation cards
            invitations = self._page.query_selector_all(
                '.invitation-card, '
                '[data-test-id="invitation-card"], '
                '.mn-invitation-list li, '
                '.artdeco-list__item'
            )

            for invite in invitations:
                try:
                    # Extract name
                    name_el = invite.query_selector(
                        '.invitation-card__title, '
                        'span.mn-connection-card__name, '
                        '.artdeco-entity-lockup__title span, '
                        'strong, span[dir="ltr"]'
                    )
                    name = name_el.inner_text().strip() if name_el else 'Unknown'

                    # Extract subtitle/headline
                    subtitle_el = invite.query_selector(
                        '.invitation-card__subtitle, '
                        'span.mn-connection-card__occupation, '
                        '.artdeco-entity-lockup__subtitle span'
                    )
                    subtitle = subtitle_el.inner_text().strip() if subtitle_el else ''

                    item_id = f"conn_{hash(name + subtitle)}"
                    if item_id in self._processed_ids:
                        continue

                    items.append({
                        'id': item_id,
                        'type': 'connection_request',
                        'name': name,
                        'headline': subtitle,
                    })
                except Exception as exc:
                    self.logger.warning(f'Error parsing invitation: {exc}')

        except PlaywrightTimeout:
            self.logger.warning('Timeout loading connection requests page.')
        except Exception as exc:
            self.logger.error(f'Error checking connections: {exc}')

        return items

    def _check_messages(self) -> list:
        """Check LinkedIn messaging for unread messages."""
        items = []
        try:
            self._page.goto('https://www.linkedin.com/messaging/', timeout=30000)
            self._page.wait_for_load_state('domcontentloaded')
            self._page.wait_for_timeout(3000)

            # Find unread message threads
            unread_threads = self._page.query_selector_all(
                '.msg-conversation-card--unread, '
                'li.msg-conversation-listitem--unread, '
                '[class*="unread"]'
            )

            for thread in unread_threads:
                try:
                    # Extract sender name
                    name_el = thread.query_selector(
                        '.msg-conversation-card__participant-names, '
                        '.msg-conversation-listitem__participant-names, '
                        'h3 span, span[class*="truncate"]'
                    )
                    name = name_el.inner_text().strip() if name_el else 'Unknown'

                    # Extract message preview
                    preview_el = thread.query_selector(
                        '.msg-conversation-card__message-snippet, '
                        '.msg-conversation-card__message-snippet-body, '
                        'p[class*="snippet"]'
                    )
                    preview = preview_el.inner_text().strip() if preview_el else ''

                    item_id = f"msg_{hash(name + preview)}"
                    if item_id in self._processed_ids:
                        continue

                    items.append({
                        'id': item_id,
                        'type': 'message',
                        'name': name,
                        'preview': preview,
                    })
                except Exception as exc:
                    self.logger.warning(f'Error parsing message thread: {exc}')

        except PlaywrightTimeout:
            self.logger.warning('Timeout loading messages page.')
        except Exception as exc:
            self.logger.error(f'Error checking messages: {exc}')

        return items

    # ------------------------------------------------------------------
    # BaseWatcher abstract implementations
    # ------------------------------------------------------------------

    def check_for_updates(self) -> list:
        try:
            self._ensure_browser()
        except Exception as exc:
            self.logger.error(f'Failed to launch browser: {exc}')
            self._close_browser()
            return []

        if not self._login_if_needed():
            return []

        all_items = []

        # Check connection requests
        connections = self._check_connection_requests()
        if connections:
            self.logger.info(f'Found {len(connections)} new connection request(s).')
            all_items.extend(connections)

        # Check messages
        messages = self._check_messages()
        if messages:
            self.logger.info(f'Found {len(messages)} unread message(s).')
            all_items.extend(messages)

        if not all_items:
            self.logger.info('No new LinkedIn activity found.')

        return all_items

    def create_action_file(self, item: dict) -> Path:
        name_safe = ''.join(
            c if c.isalnum() or c in ' -_' else '_'
            for c in item['name']
        )[:40].strip()
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"{timestamp}_linkedin_{item['type']}_{name_safe}.md"
        filepath = self.needs_action / filename

        content = self._build_markdown(item)

        try:
            filepath.write_text(content, encoding='utf-8')
            self.logger.info(f'Created action file: {filepath.name}')
        except OSError as exc:
            self.logger.error(f'Could not write action file {filepath}: {exc}')
            return filepath

        self._processed_ids.add(item['id'])
        self._save_processed_ids()
        return filepath

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _build_markdown(item: dict) -> str:
        item_type = item['type']
        now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

        if item_type == 'connection_request':
            return f"""---
type: linkedin
subtype: connection_request
from: {item['name']}
headline: {item.get('headline', '')}
priority: medium
status: pending
created: {now}
---

# LinkedIn Connection Request: {item['name']}

## Details
| Field    | Value |
|----------|-------|
| From     | {item['name']} |
| Headline | {item.get('headline', 'N/A')} |
| Type     | Connection Request |
| Time     | {now} |

---

## Suggested Actions
- [ ] View profile on LinkedIn
- [ ] Accept connection request
- [ ] Ignore / decline
- [ ] Send a personalized note after accepting

---

## Notes
<!-- Add any notes or context here -->
"""
        else:  # message
            return f"""---
type: linkedin
subtype: message
from: {item['name']}
priority: medium
status: pending
created: {now}
---

# LinkedIn Message: {item['name']}

## Details
| Field   | Value |
|---------|-------|
| From    | {item['name']} |
| Preview | {item.get('preview', 'N/A')} |
| Type    | Direct Message |
| Time    | {now} |

## Message Preview
> {item.get('preview', '(no preview available)')}

---

## Suggested Actions
- [ ] Read full conversation on LinkedIn
- [ ] Reply to sender
- [ ] Delegate to appropriate team member
- [ ] Schedule follow-up
- [ ] No action needed

---

## Notes
<!-- Add any notes or context here -->
"""

    def run(self):
        try:
            super().run()
        except KeyboardInterrupt:
            self.logger.info('Shutting down LinkedIn Watcher...')
        finally:
            self._close_browser()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    setup_logging()
    logger = logging.getLogger('main')

    from dotenv import load_dotenv
    load_dotenv()

    vault_path = os.environ.get('VAULT_PATH')
    session_path = os.environ.get('LINKEDIN_SESSION_PATH')
    li_email = os.environ.get('LINKEDIN_EMAIL', '')
    li_password = os.environ.get('LINKEDIN_PASSWORD', '')

    if not vault_path:
        logger.critical('VAULT_PATH is not set. Exiting.')
        raise SystemExit(1)

    if not session_path:
        logger.critical('LINKEDIN_SESSION_PATH is not set. Exiting.')
        raise SystemExit(1)

    logger.info('LinkedIn Watcher starting...')
    logger.info(f'Vault path:   {vault_path}')
    logger.info(f'Session path: {session_path}')
    logger.info(f'Email:        {li_email or "(not set - session login only)"}')

    watcher = LinkedInWatcher(
        vault_path=vault_path,
        session_path=session_path,
        email=li_email,
        password=li_password,
    )
    watcher.run()
