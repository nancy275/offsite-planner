"""Who changed what through the app: one JSON line per request that changed something, under DATA_DIR.

Once the workspace is shared, anyone given the app can record replies and edit the email template, so every change
is logged with the time, the requester's participant key (``owner``, ``user:<id>`` or ``agent:<id>``), whether it
was the owner, and the route. The email or agent name beside it is for reading only. The log is bounded: once it
grows past ``MAX_BYTES``, the write that crossed the line cuts it back to its newest ``KEEP_LINES`` lines.
"""

import json
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

LOG_NAME = "access-log.jsonl"
MAX_BYTES = 1_000_000
KEEP_LINES = 3000

_lock = threading.Lock()


def log_path(data_dir: Path) -> Path:
    return data_dir / LOG_NAME


def record_change(data_dir: Path, entry: dict[str, Any]) -> None:
    """Append one change, trimming the log to its newest lines once it is too long."""
    line = json.dumps({"at": datetime.now().astimezone().isoformat(timespec="seconds"), **entry}, ensure_ascii=False)
    with _lock:
        data_dir.mkdir(parents=True, exist_ok=True)
        path = log_path(data_dir)
        with path.open("a") as handle:
            handle.write(line + "\n")
        if path.stat().st_size > MAX_BYTES:
            lines = path.read_text().splitlines()
            temporary = path.with_suffix(".jsonl.tmp")
            temporary.write_text("\n".join(lines[-KEEP_LINES:]) + "\n")
            os.replace(temporary, path)


def read_changes(data_dir: Path) -> list[dict[str, Any]]:
    path = log_path(data_dir)
    return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []
