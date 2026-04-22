import os
import json
import base64
import logging
import logging.handlers
from pathlib import Path
from datetime import datetime
from email.utils import parsedate_to_datetime
from dotenv import load_dotenv

load_dotenv()

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from base_watcher import BaseWatcher

# --- Constants ---
SCOPES = ['https://www.googleapis.com/auth/gmail.readonly']
PROCESSED_LOG = 'Logs/processed_emails.json'
TOKEN_PATH = 'token.json'


def setup_logging() -> None:
    """Configure root logger with rotating file handler and console output."""
    log_dir = Path('Logs')
    log_dir.mkdir(exist_ok=True)

    fmt = logging.Formatter('%(asctime)s | %(levelname)-8s | %(name)s | %(message)s')

    file_handler = logging.handlers.RotatingFileHandler(
        log_dir / 'gmail_watcher.log',
        maxBytes=5 * 1024 * 1024,  # 5 MB
        backupCount=3,
        encoding='utf-8',
    )
    file_handler.setFormatter(fmt)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(fmt)

    logging.basicConfig(level=logging.INFO, handlers=[file_handler, console_handler])


class GmailWatcher(BaseWatcher):
    """Watches Gmail for unread + important emails and writes action files to the vault."""

    def __init__(self, vault_path: str, creds_path: str, check_interval: int = 120):
        super().__init__(vault_path, check_interval)
        self.creds_path = Path(creds_path)
        self.processed_log = Path(PROCESSED_LOG)
        self.token_path = Path(TOKEN_PATH)
        self.service = None
        self._processed_ids: set[str] = set()

        self._ensure_dirs()
        self._load_processed_ids()

    # ------------------------------------------------------------------
    # Setup helpers
    # ------------------------------------------------------------------

    def _ensure_dirs(self) -> None:
        """Make sure required directories exist."""
        self.needs_action.mkdir(parents=True, exist_ok=True)
        self.processed_log.parent.mkdir(parents=True, exist_ok=True)

    def _load_processed_ids(self) -> None:
        """Load previously processed email IDs from disk."""
        if self.processed_log.exists():
            try:
                with self.processed_log.open('r', encoding='utf-8') as f:
                    self._processed_ids = set(json.load(f))
                self.logger.info(f'Loaded {len(self._processed_ids)} processed email IDs.')
            except (json.JSONDecodeError, OSError) as exc:
                self.logger.warning(f'Could not load processed IDs — starting fresh. ({exc})')
                self._processed_ids = set()

    def _save_processed_ids(self) -> None:
        """Persist processed email IDs to disk."""
        try:
            with self.processed_log.open('w', encoding='utf-8') as f:
                json.dump(list(self._processed_ids), f, indent=2)
        except OSError as exc:
            self.logger.error(f'Failed to save processed IDs: {exc}')

    # ------------------------------------------------------------------
    # Authentication
    # ------------------------------------------------------------------

    def _authenticate(self) -> None:
        """Obtain (or refresh) OAuth2 credentials and build the Gmail service."""
        creds = None

        if self.token_path.exists():
            try:
                creds = Credentials.from_authorized_user_file(str(self.token_path), SCOPES)
                self.logger.info('Loaded existing token from token.json.')
            except Exception as exc:
                self.logger.warning(f'Could not load token.json: {exc}')

        # Refresh if expired, or run first-time OAuth flow
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                self.logger.info('Refreshing expired access token…')
                try:
                    creds.refresh(Request())
                except Exception as exc:
                    self.logger.warning(f'Token refresh failed, re-authenticating: {exc}')
                    creds = None

            if not creds:
                if not self.creds_path.exists():
                    raise FileNotFoundError(
                        f'Gmail credentials file not found: {self.creds_path}\n'
                        'Download it from Google Cloud Console and set GMAIL_CREDS.'
                    )
                self.logger.info('Starting OAuth2 login flow (browser will open)…')
                flow = InstalledAppFlow.from_client_secrets_file(
                    str(self.creds_path), SCOPES
                )
                creds = flow.run_local_server(port=0)

            # Persist the token so future runs skip the browser flow
            try:
                with self.token_path.open('w', encoding='utf-8') as f:
                    f.write(creds.to_json())
                self.logger.info('Saved token to token.json.')
            except OSError as exc:
                self.logger.warning(f'Could not save token.json: {exc}')

        self.service = build('gmail', 'v1', credentials=creds)
        self.logger.info('Gmail service authenticated and ready.')

    # ------------------------------------------------------------------
    # Email helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _get_header(headers: list[dict], name: str) -> str:
        """Return the value of a named email header, or empty string."""
        for h in headers:
            if h.get('name', '').lower() == name.lower():
                return h.get('value', '')
        return ''

    @staticmethod
    def _decode_body(part: dict) -> str:
        """Base64-decode the body of a message part."""
        data = part.get('body', {}).get('data', '')
        if data:
            return base64.urlsafe_b64decode(data).decode('utf-8', errors='replace')
        return ''

    def _parse_email(self, msg_id: str) -> dict | None:
        """Fetch and parse a single Gmail message into a plain dict."""
        try:
            raw = self.service.users().messages().get(
                userId='me', id=msg_id, format='full'
            ).execute()
        except HttpError as exc:
            self.logger.error(f'Failed to fetch message {msg_id}: {exc}')
            return None

        headers = raw.get('payload', {}).get('headers', [])
        sender  = self._get_header(headers, 'From')
        subject = self._get_header(headers, 'Subject') or '(No Subject)'
        date_raw = self._get_header(headers, 'Date')

        try:
            date_str = parsedate_to_datetime(date_raw).strftime('%Y-%m-%d %H:%M:%S %Z')
        except Exception:
            date_str = date_raw or 'Unknown Date'

        snippet = raw.get('snippet', '').strip()
        labels  = raw.get('labelIds', [])

        return {
            'id':      msg_id,
            'sender':  sender,
            'subject': subject,
            'date':    date_str,
            'snippet': snippet,
            'labels':  labels,
        }

    # ------------------------------------------------------------------
    # BaseWatcher abstract implementations
    # ------------------------------------------------------------------

    def check_for_updates(self) -> list:
        """Return a list of parsed email dicts for unread + important messages."""
        if self.service is None:
            self._authenticate()

        try:
            response = self.service.users().messages().list(
                userId='me',
                q='is:unread',
                maxResults=50,
            ).execute()
        except HttpError as exc:
            self.logger.error(f'Gmail list request failed: {exc}')
            return []

        messages = response.get('messages', [])
        if not messages:
            self.logger.debug('No new unread+important emails found.')
            return []

        new_emails = []
        for msg_stub in messages:
            msg_id = msg_stub['id']
            if msg_id in self._processed_ids:
                continue
            parsed = self._parse_email(msg_id)
            if parsed:
                new_emails.append(parsed)

        self.logger.info(f'Found {len(new_emails)} new email(s) to process.')
        return new_emails

    def create_action_file(self, item: dict) -> Path:
        """Write a Markdown action file to the vault's Needs_Action folder."""
        # Build a safe filename from date + sender domain + message ID fragment
        sender_domain = item['sender'].split('@')[-1].split('>')[0].strip() if '@' in item['sender'] else 'unknown'
        safe_subject  = ''.join(c if c.isalnum() or c in ' -_' else '_' for c in item['subject'])[:50].strip()
        timestamp     = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename      = f"{timestamp}_{sender_domain}_{safe_subject}.md"
        filepath      = self.needs_action / filename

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
    # Markdown builder
    # ------------------------------------------------------------------

    @staticmethod
    def _build_markdown(item: dict) -> str:
        labels_str = ', '.join(item.get('labels', [])) or 'None'
        return f"""---
type: action-required
source: Gmail
created: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
email_id: {item['id']}
---

# Email: {item['subject']}

## Details
| Field   | Value |
|---------|-------|
| From    | {item['sender']} |
| Subject | {item['subject']} |
| Date    | {item['date']} |
| Labels  | {labels_str} |

## Snippet
> {item['snippet']}

---

## Suggested Actions
- [ ] Read full email in Gmail
- [ ] Reply to sender
- [ ] Delegate to appropriate team member
- [ ] Schedule follow-up
- [ ] File / archive after handling
- [ ] No action needed — close this note

---

## Notes
<!-- Add any notes or context here -->
"""


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    setup_logging()
    logger = logging.getLogger('main')

    vault_path = os.environ.get('VAULT_PATH')
    creds_path = os.environ.get('GMAIL_CREDS')

    if not vault_path:
        logger.critical('Environment variable VAULT_PATH is not set. Exiting.')
        raise SystemExit(1)

    if not creds_path:
        logger.critical('Environment variable GMAIL_CREDS is not set. Exiting.')
        raise SystemExit(1)

    watcher = GmailWatcher(
        vault_path=vault_path,
        creds_path=creds_path,
        check_interval=120,
    )
    watcher.run()
