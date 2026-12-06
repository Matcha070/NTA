"""Knowledge Base: อ่านหน้า docs/kb/*.md และค้นหน้าที่ตรงกับคำถาม.

RAG แบบเล็กสุด ไม่มี embedding: ภาษาไทยไม่เว้นวรรคระหว่างคำ จึงดูว่า
"คำค้น" ของแต่ละหน้าอยู่ในคำถามไหม แล้วให้คะแนนตามความยาวคำที่ตรง
(คำยาวเจาะจงกว่า เช่น "ปิงไม่นิ่ง" ชนะ "ปิง").
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

KB_DIR = Path(__file__).resolve().parents[2] / "docs" / "kb"
MAX_RESULTS = 3
KEYWORDS = "คำค้น:"
SUMMARY = "สรุป:"


class KbFormatError(ValueError):
    """หน้า kb ผิดรูปแบบ (ข้อความบอกชื่อไฟล์เสมอ)."""


@dataclass(frozen=True)
class Page:
    slug: str
    title: str
    keywords: tuple[str, ...]
    summary: str
    body: str


def parse_page(path: Path) -> Page:
    title = keywords = summary = None
    rest: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if title is None and line.startswith("# "):
            title = line[2:].strip()
        elif keywords is None and line.startswith(KEYWORDS):
            keywords = tuple(k.strip().lower() for k in line[len(KEYWORDS):].split(",") if k.strip())
        elif summary is None and line.startswith(SUMMARY):
            summary = line[len(SUMMARY):].strip()
        else:
            rest.append(line)
    for value, what in ((title, "'# ชื่อ'"), (keywords, KEYWORDS), (summary, SUMMARY)):
        if not value:
            raise KbFormatError(f"{path.name}: ไม่มีบรรทัด {what}")
    return Page(path.stem, title, keywords, summary, "\n".join(rest).strip())


def load(directory: Path = KB_DIR) -> list[Page]:
    return [parse_page(p) for p in sorted(Path(directory).glob("*.md")) if p.stem.lower() != "readme"]


def _matches(keyword: str, query: str) -> bool:
    if keyword.isascii():
        # ขอบคำแบบ ASCII: "ms" ไม่ตรง "items" แต่ "nat" ที่ติดคำไทยยังตรง ("natคือ")
        return re.search(rf"(?<![a-z0-9]){re.escape(keyword)}(?![a-z0-9])", query) is not None
    return keyword in query


def search(query: str, pages: list[Page] | None = None, limit: int = MAX_RESULTS) -> list[Page]:
    if pages is None:
        pages = load()
    q = " ".join(query.lower().split())
    if not q:
        return []
    scored = [(sum(len(k) for k in p.keywords if _matches(k, q)), p) for p in pages]
    scored = sorted((s for s in scored if s[0] > 0), key=lambda s: (-s[0], s[1].slug))
    return [p for _, p in scored[: max(1, min(limit, MAX_RESULTS))]]
