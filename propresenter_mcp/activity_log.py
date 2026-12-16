"""Activity log: one line per action the AI takes on the screens.

File: PROPRESENTER_LOG, or 'propresenter_ai_activity.log' in your home folder.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path


def path() -> Path:
    return Path(os.environ.get("PROPRESENTER_LOG") or Path.home() / "propresenter_ai_activity.log")


def write(line: str) -> None:
    try:
        with path().open("a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {line}\n")
    except OSError:
        pass  # never let logging break a live service


def tail(n: int = 20) -> str:
    try:
        lines = path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    return "\n".join(lines[-max(1, n):])
