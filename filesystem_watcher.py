"""
filesystem_watcher.py — File-Drop Watcher (Bronze + Silver Tier)
=================================================================
PDF Section 2A — Perception Layer / Watcher Architecture
Skill:  skills/file_watcher/SKILL.md

Monitors AI_Employee_Vault/Inbox/ every 5 seconds for new files.
For each new file, creates a structured .md action file in /Needs_Action/
so the orchestrator can process it.

Processed filenames are saved to Logs/processed_files.json — no file
triggers an action twice.

Usage:
    python filesystem_watcher.py
    python filesystem_watcher.py --vault "D:/Digital_FTEs/Silver Tier/AI_Employee_Vault"
    python filesystem_watcher.py --interval 10
"""

import os
import sys
import json
import logging
import argparse
from pathlib import Path
from datetime import datetime
from dotenv import load_dotenv

from base_watcher import BaseWatcher

load_dotenv()

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
VAULT_PATH     = Path(os.getenv("VAULT_PATH", "./AI_Employee_Vault"))
INBOX_DIR      = VAULT_PATH / "Inbox"
NEEDS_ACTION   = VAULT_PATH / "Needs_Action"
LOGS_DIR       = VAULT_PATH / "Logs"
PROCESSED_FILE = LOGS_DIR / "processed_files.json"

CHECK_INTERVAL = 5   # seconds

# File extensions to skip (system/temp files)
SKIP_EXTENSIONS = {".tmp", ".part", ".crdownload", ".download", ".swp", ".lock"}
SKIP_PREFIXES   = (".", "~", "_")

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    handlers=[
        logging.StreamHandler(),
    ]
)


def _add_file_log_handler(logs_dir: Path) -> None:
    logs_dir.mkdir(parents=True, exist_ok=True)
    fh = logging.FileHandler(logs_dir / "file_watcher.log", encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s — %(message)s"))
    logging.getLogger().addHandler(fh)


# ---------------------------------------------------------------------------
# Helper: MIME-like type label from extension
# ---------------------------------------------------------------------------
_TYPE_MAP = {
    ".pdf": "PDF",
    ".docx": "Word Document",
    ".doc": "Word Document",
    ".xlsx": "Excel Spreadsheet",
    ".xls": "Excel Spreadsheet",
    ".csv": "CSV",
    ".txt": "Text File",
    ".md": "Markdown",
    ".png": "Image",
    ".jpg": "Image",
    ".jpeg": "Image",
    ".gif": "Image",
    ".zip": "Archive",
    ".tar": "Archive",
    ".gz": "Archive",
    ".mp4": "Video",
    ".mp3": "Audio",
    ".json": "JSON",
    ".xml": "XML",
    ".html": "HTML",
}


def _file_type(path: Path) -> str:
    return _TYPE_MAP.get(path.suffix.lower(), f"{path.suffix.upper()} File" if path.suffix else "Unknown")


# ---------------------------------------------------------------------------
# FileSystemWatcher
# ---------------------------------------------------------------------------
class FileSystemWatcher(BaseWatcher):
    """
    Watches AI_Employee_Vault/Inbox/ for new files.
    Extends BaseWatcher (PDF Section 2A core watcher pattern).
    """

    def __init__(self, vault_path: str, check_interval: int = CHECK_INTERVAL):
        super().__init__(vault_path, check_interval)
        self.inbox    = self.vault_path / "Inbox"
        self.logs_dir = self.vault_path / "Logs"
        self.processed_file = self.logs_dir / "processed_files.json"
        self.logger   = logging.getLogger("FileSystemWatcher")
        self._processed: set[str] = set()

        self._init_dirs()
        self._load_processed()

    # ------------------------------------------------------------------
    # Initialisation
    # ------------------------------------------------------------------

    def _init_dirs(self) -> None:
        self.inbox.mkdir(parents=True, exist_ok=True)
        self.needs_action.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)

    def _load_processed(self) -> None:
        """Load previously-processed filenames from the dedup log."""
        if self.processed_file.exists():
            try:
                data = json.loads(self.processed_file.read_text(encoding="utf-8"))
                self._processed = set(data) if isinstance(data, list) else set()
                self.logger.info(f"Loaded {len(self._processed)} processed file(s) from dedup log.")
            except Exception as e:
                self.logger.warning(f"Could not read dedup log ({e}), starting fresh.")
                self._processed = set()
        else:
            self._processed = set()

    def _save_processed(self) -> None:
        """Persist the dedup set to disk."""
        try:
            self.processed_file.write_text(
                json.dumps(sorted(self._processed), indent=2),
                encoding="utf-8"
            )
        except Exception as e:
            self.logger.error(f"Could not save dedup log: {e}")

    # ------------------------------------------------------------------
    # BaseWatcher interface
    # ------------------------------------------------------------------

    def check_for_updates(self) -> list:
        """
        Scan Inbox/ and return Path objects for new, unprocessed files.
        Skips directories, temp files, and already-processed files.
        """
        if not self.inbox.exists():
            self.logger.warning(f"Inbox folder missing: {self.inbox}")
            return []

        new_files = []
        try:
            for item in sorted(self.inbox.iterdir()):
                if item.is_dir():
                    continue
                if item.suffix.lower() in SKIP_EXTENSIONS:
                    continue
                if item.name.startswith(SKIP_PREFIXES):
                    continue
                if item.name in self._processed:
                    continue
                new_files.append(item)
        except Exception as e:
            self.logger.error(f"Could not read Inbox: {e}")

        if new_files:
            self.logger.info(f"Found {len(new_files)} new file(s) in Inbox.")
        return new_files

    def create_action_file(self, item: Path) -> Path:
        """
        Create a structured .md action file in Needs_Action/ for the given file.
        Returns the path of the created action file.
        """
        now      = datetime.now()
        stamp    = now.strftime("%Y%m%d_%H%M%S")
        safe_name = "".join(c if c.isalnum() or c in "-_." else "_" for c in item.stem)
        out_name = f"{stamp}_inbox_{safe_name}.md"
        out_path = self.needs_action / out_name

        try:
            size_bytes = item.stat().st_size
            size_str   = self._format_size(size_bytes)
        except OSError:
            size_bytes = 0
            size_str   = "unknown"

        content = f"""---
type: file_drop
source: FileSystemWatcher
created: {now.strftime('%Y-%m-%d %H:%M:%S')}
filename: {item.name}
file_type: {_file_type(item)}
size_bytes: {size_bytes}
location: Inbox/{item.name}
status: pending
priority: medium
---

# New File: {item.name}

## Details

| Field    | Value                    |
|----------|--------------------------|
| Filename | {item.name}              |
| Type     | {_file_type(item)}       |
| Size     | {size_str}               |
| Detected | {now.strftime('%Y-%m-%d %H:%M:%S')} |
| Location | Inbox/{item.name}        |

## Suggested Actions

- [ ] Review file contents
- [ ] Determine if action is required
- [ ] Process or delegate to appropriate team member
- [ ] Move to Done when complete
- [ ] No action needed — delete or archive

## Notes

<!-- Add any notes or context here -->
"""

        try:
            out_path.write_text(content, encoding="utf-8")
            self.logger.info(f"Action file created: {out_path.name}")
        except Exception as e:
            self.logger.error(f"Could not write action file for {item.name}: {e}")
            return out_path

        # Mark as processed (in memory + disk)
        self._processed.add(item.name)
        self._save_processed()
        return out_path

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _format_size(n: int) -> str:
        for unit in ("B", "KB", "MB", "GB"):
            if n < 1024:
                return f"{n:.1f} {unit}"
            n /= 1024
        return f"{n:.1f} TB"


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser(
        description="File-drop watcher: monitors Inbox/ and creates Needs_Action files."
    )
    parser.add_argument(
        "--vault", "-v",
        default=str(VAULT_PATH),
        help="Path to the Obsidian vault root (default: VAULT_PATH env var).",
    )
    parser.add_argument(
        "--interval", "-i",
        type=int,
        default=CHECK_INTERVAL,
        help=f"Polling interval in seconds (default: {CHECK_INTERVAL}).",
    )
    args = parser.parse_args()

    vault = Path(args.vault)
    _add_file_log_handler(vault / "Logs")

    watcher = FileSystemWatcher(str(vault), check_interval=args.interval)
    logger  = logging.getLogger("FileSystemWatcher")
    logger.info(f"Watching: {watcher.inbox}  (interval: {args.interval}s)")
    logger.info("Drop files into the Inbox folder — action files appear in Needs_Action/")

    watcher.run()


if __name__ == "__main__":
    main()
