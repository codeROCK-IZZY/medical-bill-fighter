"""AWS Lambda entry point (function URL, always-free tier). Bills are read in memory and never stored.

OpenCV and onnxruntime are too large to sit unpacked in a Lambda zip next to everything else, so the
package carries them as heavy.tar.xz; a cold start unpacks them to /tmp once (about 235 MB).
"""

from __future__ import annotations

import os
import sys
import tarfile
from pathlib import Path
from typing import Any

_handler: Any = None
HEAVY = Path(__file__).resolve().parent.parent / "heavy.tar.xz"
UNPACKED = Path("/tmp/itemize-heavy")  # noqa: S108 - Lambda's only writable place


def _unpack() -> None:
    if not HEAVY.exists():
        return
    done = UNPACKED / ".done"
    if not done.exists():
        with tarfile.open(HEAVY) as t:
            t.extractall(UNPACKED, filter="data")
        done.touch()
    if str(UNPACKED) not in sys.path:
        sys.path.insert(0, str(UNPACKED))


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    global _handler
    if _handler is None:
        _unpack()
        os.environ.setdefault("ITEMIZE_OCR_THREADS", "2")
        from mangum import Mangum

        from itemize.api import create_app

        _handler = Mangum(create_app(), lifespan="off")
    result: dict[str, Any] = _handler(event, context)
    return result
