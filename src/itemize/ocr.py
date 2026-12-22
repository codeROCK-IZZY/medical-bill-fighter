"""Reading photos and scans with RapidOCR (PaddleOCR detection and recognition models on onnxruntime)."""

from __future__ import annotations

import os
import threading
from typing import Any

from itemize.layout import Row, from_boxes

_engine: Any = None
_lock = threading.Lock()


def available() -> bool:
    try:
        import rapidocr  # noqa: F401
    except ImportError:
        return False
    return True


def engine() -> Any:
    global _engine
    with _lock:
        if _engine is None:
            from rapidocr import RapidOCR

            threads = int(os.environ.get("ITEMIZE_OCR_THREADS", "0")) or max(1, min(4, os.cpu_count() or 1))
            _engine = RapidOCR(
                params={
                    "Global.use_cls": False,
                    "Global.log_level": "error",
                    "Global.max_side_len": 2400,
                    "EngineConfig.onnxruntime.intra_op_num_threads": threads,
                    "EngineConfig.onnxruntime.inter_op_num_threads": 1,
                }
            )
    return _engine


Boxes = tuple[list[list[tuple[float, float]]], list[str], list[float]]


def boxes(img: Any) -> Boxes:
    """img: a PIL image, a numpy array or a file path. Text boxes as quadrilaterals, their text and confidence."""
    if hasattr(img, "convert"):
        import numpy as np

        img = np.asarray(img.convert("RGB"))
    res = engine()(img)
    if res is None or res.boxes is None or res.txts is None:
        return [], [], []
    quads = [[(float(x), float(y)) for x, y in b] for b in res.boxes]
    return quads, [str(t) for t in res.txts], [float(s) for s in res.scores]


def read_image(img: Any, page: int = 0) -> list[Row]:
    quads, txts, scores = boxes(img)
    return from_boxes(quads, txts, scores, page)
