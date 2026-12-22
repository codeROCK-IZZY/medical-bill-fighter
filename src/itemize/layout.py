"""Turning a page (OCR boxes, PDF words or pasted text) into printed rows of positioned tokens."""

from __future__ import annotations

import math
import re
import statistics
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from itemize.money import find_dates, parse_money

CHAR_W = 11.0  # pasted text: one character is this many "pixels" wide
LINE_H = 30.0


@dataclass
class Token:
    text: str
    x0: float
    x1: float
    y0: float
    y1: float
    page: int = 0
    conf: float = 1.0

    @property
    def xc(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def yc(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def h(self) -> float:
        return max(1.0, self.y1 - self.y0)


@dataclass
class Row:
    tokens: list[Token] = field(default_factory=list)
    page: int = 0

    @property
    def y(self) -> float:
        return statistics.fmean(t.yc for t in self.tokens) if self.tokens else 0.0

    @property
    def h(self) -> float:
        return statistics.median(t.h for t in self.tokens) if self.tokens else LINE_H

    @property
    def text(self) -> str:
        return " ".join(t.text for t in self.tokens)


_SPLIT_MONEY = re.compile(r"(?<!\S)(\(?-?\$?\s?-?\d{1,3}(?:,\d{3})*\.\d{2}\)?(?:-|\s?CR)?)(?!\S)")
_GLUED_DATE = re.compile(
    r"^((?:\d{1,2}/\d{1,2}/\d{2,4})|(?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s?\d{1,2}(?:,\s?\d{4})?))(?=[A-Z#(])"
)


def split_token(t: Token) -> list[Token]:
    """Pull dollar amounts and a leading date out of a phrase so each can find its column."""
    text = t.text.strip()
    if not text:
        return []
    if parse_money(text):
        return [t]
    pieces: list[tuple[int, int]] = []
    g = _GLUED_DATE.match(text)
    if g:
        pieces.append((0, g.end()))
    else:
        for h in find_dates(text):
            if h.start == 0:
                pieces.append((0, h.end))
            break
    for m in _SPLIT_MONEY.finditer(text):
        if parse_money(m.group(1)):
            pieces.append((m.start(1), m.end(1)))
    if not pieces:
        return [t]
    out: list[Token] = []
    width = (t.x1 - t.x0) / max(1, len(text))
    cut = 0
    for a, b in sorted(pieces):
        if a > cut and text[cut:a].strip():
            out.append(_sub(t, text, cut, a, width))
        out.append(_sub(t, text, a, b, width))
        cut = b
    if text[cut:].strip():
        out.append(_sub(t, text, cut, len(text), width))
    return out


def _sub(t: Token, text: str, a: int, b: int, width: float) -> Token:
    seg = text[a:b]
    lead = len(seg) - len(seg.lstrip())
    trail = len(seg) - len(seg.rstrip())
    return Token(seg.strip(), t.x0 + (a + lead) * width, t.x0 + (b - trail) * width, t.y0, t.y1, t.page, t.conf)


def from_text(text: str, page: int = 0) -> list[Row]:
    """Pasted or extracted text: runs of 2+ spaces separate columns."""
    rows: list[Row] = []
    for i, line in enumerate(text.replace("\t", "    ").splitlines()):
        toks: list[Token] = []
        for m in re.finditer(r"\S+(?: \S+)*", line):
            t = Token(m.group(0), m.start() * CHAR_W, m.end() * CHAR_W, i * LINE_H, i * LINE_H + LINE_H * 0.7, page)
            toks.extend(split_token(t))
        if toks:
            rows.append(Row(toks, page))
    return rows


SPLIT_DEG = 3.0  # two runs of text this far apart in angle are two pieces of paper (or a pasted-in picture)


def _box_angle(b: Sequence[Sequence[float]]) -> float:
    (x0, y0), (x1, y1) = b[0], b[1]
    return math.atan2(y1 - y0, x1 - x0)


def _angle_groups(boxes: Sequence[Sequence[Sequence[float]]]) -> list[list[int]]:
    """Split boxes into groups that share a tilt; a single group in the usual case."""
    long = sorted((_box_angle(b), i) for i, b in enumerate(boxes) if b[1][0] - b[0][0] > 40)
    if len(long) < 16:
        return [list(range(len(boxes)))]
    gaps = [(long[k + 1][0] - long[k][0], k) for k in range(len(long) - 1)]
    gap, k = max(gaps)
    lo, hi = k + 1, len(long) - k - 1
    if math.degrees(gap) < SPLIT_DEG or min(lo, hi) < max(8, 0.2 * len(long)):
        return [list(range(len(boxes)))]
    centres = (statistics.median(a for a, _ in long[:lo]), statistics.median(a for a, _ in long[lo:]))
    groups: list[list[int]] = [[], []]
    for i, b in enumerate(boxes):
        a = _box_angle(b)
        groups[0 if abs(a - centres[0]) <= abs(a - centres[1]) else 1].append(i)
    return groups


def from_boxes(boxes: Sequence[Sequence[Sequence[float]]], texts: Sequence[str], scores: Sequence[float], page: int = 0) -> list[Row]:
    """OCR output: quadrilaterals (clockwise from top-left). Undo the tilt before forming rows.

    A page can hold text at two angles (a statement photographed on top of a letter, or a
    brochure with a tilted sample bill); each angle is straightened and grouped on its own.
    """
    out: list[tuple[float, list[Row]]] = []
    for group in _angle_groups(boxes):
        angles = [_box_angle(boxes[i]) for i in group if boxes[i][1][0] - boxes[i][0][0] > 40]
        ang = statistics.median(angles) if angles else 0.0
        ca, sa = math.cos(-ang), math.sin(-ang)
        toks: list[Token] = []
        for i in group:
            pts = [(x * ca - y * sa, x * sa + y * ca) for x, y in boxes[i]]
            xs, ys = [q[0] for q in pts], [q[1] for q in pts]
            toks.extend(split_token(Token(texts[i], min(xs), max(xs), min(ys), max(ys), page, float(scores[i]))))
        rows = group_rows(toks)
        money = sum(1 for r in rows for t in r.tokens if parse_money(t.text))
        out.append((money, rows))
    # the part with the fewest amounts (the surrounding letter or guide) first, the bill after it
    out.sort(key=lambda g: g[0])
    return [r for _, rows in out for r in rows]


def from_words(words: Iterable[dict[str, float | str]], page: int = 0) -> list[Row]:
    """pdfplumber words: join neighbours into phrases, then form rows."""
    toks = [Token(str(w["text"]), float(w["x0"]), float(w["x1"]), float(w["top"]), float(w["bottom"]), page) for w in words]
    rows = group_rows(toks)
    out = []
    for r in rows:
        merged: list[Token] = []
        for t in r.tokens:
            if merged:
                p = merged[-1]
                gap = t.x0 - p.x1
                plain = not parse_money(t.text) and not parse_money(p.text)
                if plain and gap < 0.9 * r.h and not _is_date_token(p.text):
                    merged[-1] = Token(f"{p.text} {t.text}", p.x0, t.x1, min(p.y0, t.y0), max(p.y1, t.y1), page)
                    continue
            merged.append(t)
        split: list[Token] = []
        for t in merged:
            split.extend(split_token(t))
        out.append(Row(split, page))
    return out


def _is_date_token(s: str) -> bool:
    hits = find_dates(s)
    return bool(hits) and hits[0].start == 0 and hits[0].end == len(s.strip())


def group_rows(tokens: list[Token]) -> list[Row]:
    rows: list[Row] = []
    for page in sorted({t.page for t in tokens}):
        toks = sorted((t for t in tokens if t.page == page), key=lambda t: t.yc)
        if not toks:
            continue
        hmed = statistics.median(t.h for t in toks)
        current: list[Token] = []
        cy = 0.0
        for t in toks:
            if current and abs(t.yc - cy) <= 0.5 * hmed:
                current.append(t)
                cy = statistics.fmean(x.yc for x in current)
            else:
                if current:
                    rows.append(Row(sorted(current, key=lambda x: x.x0), page))
                current, cy = [t], t.yc
        if current:
            rows.append(Row(sorted(current, key=lambda x: x.x0), page))
    return rows
