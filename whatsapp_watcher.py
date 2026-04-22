import os
import json
import time
import logging
import logging.handlers
from pathlib import Path
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
from base_watcher import BaseWatcher

# --- Constants ---
PROCESSED_LOG = 'Logs/processed_whatsapp.json'

# Multiple selectors — WhatsApp changes DOM frequently
CHAT_SELECTORS = [
    '#pane-side',
    '[data-testid="chat-list"]',
    '[data-testid="chatlist-header"]',
    'div[aria-label="Chat list"]',
    'div[role="grid"]',
    '[data-testid="default-user"]',
]
CHAT_SELECTOR_COMBINED = ', '.join(CHAT_SELECTORS)


def setup_logging() -> None:
    """Configure root logger with rotating file handler and console output."""
    log_dir = Path('Logs')
    log_dir.mkdir(exist_ok=True)

    fmt = logging.Formatter('%(asctime)s | %(levelname)-8s | %(name)s | %(message)s')

    file_handler = logging.handlers.RotatingFileHandler(
        log_dir / 'whatsapp_watcher.log',
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding='utf-8',
    )
    file_handler.setFormatter(fmt)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(fmt)

    logging.basicConfig(level=logging.INFO, handlers=[file_handler, console_handler])


class WhatsAppWatcher(BaseWatcher):
    """Watches WhatsApp Web for unread messages containing priority keywords."""

    def __init__(self, vault_path: str, session_path: str):
        super().__init__(vault_path, check_interval=30)
        self.session_path = Path(session_path)
        self.keywords = ['urgent', 'asap', 'invoice', 'payment', 'help']
        self.processed_log = Path(PROCESSED_LOG)
        self._processed_ids: set[str] = set()
        self._playwright = None
        self._browser = None
        self._page = None
        self._consecutive_failures = 0
        self._max_failures = 5

        self._ensure_dirs()
        self._load_processed_ids()

    # ------------------------------------------------------------------
    # Setup helpers
    # ------------------------------------------------------------------

    def _ensure_dirs(self) -> None:
        """Make sure required directories exist."""
        self.needs_action.mkdir(parents=True, exist_ok=True)
        self.session_path.mkdir(parents=True, exist_ok=True)
        self.processed_log.parent.mkdir(parents=True, exist_ok=True)

    def _load_processed_ids(self) -> None:
        """Load previously processed message IDs from disk."""
        if self.processed_log.exists():
            try:
                with self.processed_log.open('r', encoding='utf-8') as f:
                    self._processed_ids = set(json.load(f))
                self.logger.info(f'Loaded {len(self._processed_ids)} processed message IDs.')
            except (json.JSONDecodeError, OSError) as exc:
                self.logger.warning(f'Could not load processed IDs — starting fresh. ({exc})')
                self._processed_ids = set()

    def _save_processed_ids(self) -> None:
        """Persist processed message IDs to disk."""
        try:
            with self.processed_log.open('w', encoding='utf-8') as f:
                json.dump(list(self._processed_ids), f, indent=2)
        except OSError as exc:
            self.logger.error(f'Failed to save processed IDs: {exc}')

    # ------------------------------------------------------------------
    # Browser management
    # ------------------------------------------------------------------

    def _ensure_browser(self) -> None:
        """Launch persistent browser context if not already running."""
        if self._browser is not None:
            return

        self.logger.info('Launching Chromium with persistent context…')
        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.launch_persistent_context(
            str(self.session_path),
            headless=False,
            user_agent=(
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/145.0.0.0 Safari/537.36'
            ),
            timeout=30000,
        )
        self._page = self._browser.pages[0] if self._browser.pages else self._browser.new_page()
        self._consecutive_failures = 0

    def _navigate_to_whatsapp(self) -> bool:
        """Navigate to WhatsApp Web and wait for the chat list to load."""
        try:
            current_url = self._page.url
            if 'web.whatsapp.com' not in current_url:
                self.logger.info('Navigating to WhatsApp Web...')
                self._page.goto('https://web.whatsapp.com', timeout=30000)

            # Check for QR code screen (session expired)
            try:
                qr = self._page.query_selector('[data-testid="qrcode"]')
                if qr is None:
                    qr = self._page.query_selector('canvas[aria-label*="QR"]')
                if qr is None:
                    qr = self._page.query_selector('div[data-ref]')
                if qr:
                    self.logger.warning(
                        'QR code detected — session expired. '
                        'Run: python whatsapp_setup.py to re-authenticate.'
                    )
                    return False
            except Exception:
                pass

            self._page.wait_for_selector(
                CHAT_SELECTOR_COMBINED,
                timeout=30000,
            )
            return True
        except PlaywrightTimeout:
            # Fallback: poll for contact names (span[title] elements).
            # WhatsApp Web's CSP blocks Playwright's wait_for_function (which uses eval),
            # so we use query_selector_all in a loop instead.
            deadline = time.time() + 10
            while time.time() < deadline:
                try:
                    if len(self._page.query_selector_all('span[title]')) > 3:
                        return True
                except Exception:
                    pass
                time.sleep(0.3)
            self.logger.warning(
                'Timed out waiting for WhatsApp Web. '
                'Please run whatsapp_setup.py to re-authenticate.'
            )
            return False
        except Exception as exc:
            err_str = str(exc).lower()
            if 'connection closed' in err_str or 'page crashed' in err_str:
                self.logger.warning(
                    'WhatsApp Web connection lost (session may be expired). '
                    'Will retry next cycle. '
                    'Run: python whatsapp_setup.py to re-authenticate if needed.'
                )
            else:
                self.logger.error(f'Navigation error: {exc}')
            self._close_browser()
            return False

    def _close_browser(self) -> None:
        """Shut down the browser and Playwright."""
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
    # BaseWatcher abstract implementations
    # ------------------------------------------------------------------

    def check_for_updates(self) -> list:
        """Scan WhatsApp Web for unread messages containing priority keywords."""
        # Back off if too many consecutive failures
        if self._consecutive_failures >= self._max_failures:
            backoff = min(60 * self._consecutive_failures, 600)
            self.logger.warning(
                f'{self._consecutive_failures} consecutive failures. '
                f'Waiting {backoff}s before retry. '
                f'Run: python whatsapp_setup.py if session expired.'
            )
            import time
            time.sleep(backoff)

        try:
            self._ensure_browser()
        except Exception as exc:
            self._consecutive_failures += 1
            err_str = str(exc).lower()
            if 'connection closed' in err_str or 'page crashed' in err_str:
                self.logger.warning(
                    f'Browser session issue (attempt {self._consecutive_failures}/{self._max_failures}). '
                    f'Will retry next cycle.'
                )
            else:
                self.logger.error(f'Failed to launch browser: {exc}')
            self._close_browser()
            return []

        if not self._navigate_to_whatsapp():
            self._consecutive_failures += 1
            return []

        try:
            # Find unread message indicators
            unread = self._page.query_selector_all('[aria-label*="unread"]')
            if not unread:
                self.logger.debug('No unread chats found.')
                self._consecutive_failures = 0
                return []

            self.logger.info(f'Found {len(unread)} unread chat(s), scanning for keywords…')
            messages = []

            for chat in unread:
                try:
                    # Extract contact name and message preview
                    contact_name = self._extract_contact_name(chat)
                    message_text = chat.inner_text()
                    msg_id = f"{contact_name}_{hash(message_text)}"

                    if msg_id in self._processed_ids:
                        continue

                    text_lower = message_text.lower()
                    matched_keywords = [kw for kw in self.keywords if kw in text_lower]

                    if matched_keywords:
                        messages.append({
                            'id': msg_id,
                            'contact': contact_name,
                            'text': message_text.strip(),
                            'keywords': matched_keywords,
                        })
                except Exception as exc:
                    self.logger.warning(f'Error reading chat element: {exc}')
                    continue

            self._consecutive_failures = 0
            self.logger.info(f'Found {len(messages)} message(s) with keywords.')
            return messages

        except PlaywrightTimeout:
            self.logger.warning('Timeout while scanning messages.')
            self._consecutive_failures += 1
            return []
        except Exception as exc:
            self._consecutive_failures += 1
            err_str = str(exc).lower()
            if 'connection closed' in err_str or 'page crashed' in err_str:
                self.logger.warning(
                    f'WhatsApp Web disconnected during scan (attempt {self._consecutive_failures}/{self._max_failures}). '
                    f'Session may be expired — run: python whatsapp_setup.py'
                )
            else:
                self.logger.error(f'Error scanning WhatsApp: {exc}')
            self._close_browser()
            return []

    def create_action_file(self, item: dict) -> Path:
        """Write a Markdown action file to the vault's Needs_Action folder."""
        contact_safe = ''.join(
            c if c.isalnum() or c in ' -_' else '_'
            for c in item['contact']
        )[:40].strip()
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"{timestamp}_whatsapp_{contact_safe}.md"
        filepath = self.needs_action / filename

        content = self._build_markdown(item)

        try:
            filepath.write_text(content, encoding='utf-8')
            self.logger.info(f'Created action file: {filepath.name}')
        except OSError as exc:
            self.logger.error(f'Could not write action file {filepath}: {exc}')
            return filepath

        # Mark as processed only after a successful write
        self._processed_ids.add(item['id'])
        self._save_processed_ids()

        return filepath

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _extract_contact_name(self, chat_element) -> str:
        """Extract the contact name from a chat list element."""
        try:
            title_el = chat_element.query_selector('[data-testid="cell-frame-title"] span[title]')
            if title_el:
                return title_el.get_attribute('title') or 'Unknown'

            title_el = chat_element.query_selector('span[title]')
            if title_el:
                return title_el.get_attribute('title') or 'Unknown'
        except Exception:
            pass
        return 'Unknown'

    @staticmethod
    def _build_markdown(item: dict) -> str:
        keywords_str = ', '.join(item['keywords'])
        return f"""---
type: whatsapp
from: {item['contact']}
keywords_found: {keywords_str}
priority: high
status: pending
created: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
---

# WhatsApp: {item['contact']}

## Details
| Field    | Value |
|----------|-------|
| From     | {item['contact']} |
| Keywords | {keywords_str} |
| Priority | High |
| Time     | {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} |

## Message
> {item['text']}

---

## Suggested Actions
- [ ] Read full conversation in WhatsApp
- [ ] Reply to sender
- [ ] Delegate to appropriate team member
- [ ] Schedule follow-up
- [ ] No action needed — close this note

---

## Notes
<!-- Add any notes or context here -->
"""

    def run(self):
        """Override run to ensure browser cleanup on shutdown."""
        try:
            super().run()
        except KeyboardInterrupt:
            self.logger.info('Shutting down WhatsApp Watcher…')
        finally:
            self._close_browser()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    setup_logging()
    logger = logging.getLogger('main')

    vault_path = os.environ.get('VAULT_PATH')
    session_path = os.environ.get('WHATSAPP_SESSION_PATH')

    if not vault_path:
        logger.critical('Environment variable VAULT_PATH is not set. Exiting.')
        raise SystemExit(1)

    if not session_path:
        logger.critical('Environment variable WHATSAPP_SESSION_PATH is not set. Exiting.')
        raise SystemExit(1)

    logger.info('WhatsApp Watcher starting…')
    logger.info(f'Vault path:   {vault_path}')
    logger.info(f'Session path: {session_path}')

    watcher = WhatsAppWatcher(
        vault_path=vault_path,
        session_path=session_path,
    )
    watcher.run()
