"""store — ความจำของการวัด: เก็บ snapshot ลง SQLite (ไฟล์เดียว data/nta.sqlite3 · ไม่ commit)

แนวคิด:
- snapshots = ปกแฟ้ม (label, เวลา, เครือข่าย, target) · tool_results = ผลตรวจแต่ละแผ่นในแฟ้ม
  → 1 snapshot มีหลายผล (one-to-many) ผูกกันด้วย foreign key
- SQL ใช้ช่อง `?` เสมอ ห้ามต่อข้อความเป็น SQL เอง (กัน SQL injection — หลักเดียวกับห้าม shell=True)
- บันทึกใน transaction: ได้ครบทั้งแฟ้ม หรือไม่ได้อะไรเลย
- เวลาเก็บเป็น ISO 8601 ใน UTC → เรียงตามตัวอักษร = เรียงตามเวลา (ไม่ใช้ตัวแปลง datetime
  อัตโนมัติของ sqlite3 ที่ Python 3.12 เลิกแนะนำแล้ว)
"""

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Self

from pydantic import BaseModel

from nta.models import Snapshot, ToolResult

DEFAULT_PATH = Path("data/nta.sqlite3")

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    id        INTEGER PRIMARY KEY,
    label     TEXT NOT NULL,
    taken_at  TEXT NOT NULL,   -- ISO 8601 UTC
    network   TEXT NOT NULL,   -- JSON
    target    TEXT
);
CREATE INDEX IF NOT EXISTS snapshots_by_label ON snapshots (label, taken_at);

CREATE TABLE IF NOT EXISTS tool_results (
    id           INTEGER PRIMARY KEY,
    snapshot_id  INTEGER NOT NULL REFERENCES snapshots (id) ON DELETE CASCADE,
    position     INTEGER NOT NULL,   -- ลำดับใน snapshot
    tool         TEXT NOT NULL,
    target       TEXT,
    status       TEXT NOT NULL,
    summary      TEXT NOT NULL,
    data         TEXT NOT NULL,      -- JSON
    raw          TEXT,
    duration_ms  INTEGER NOT NULL
);
"""


class SnapshotInfo(BaseModel):
    """1 บรรทัดในรายการ snapshot — ไม่โหลดผลเต็ม"""

    id: int
    label: str
    taken_at: datetime
    target: str | None
    tools: list[str]


class Store:
    def __init__(self, path: str | Path = DEFAULT_PATH):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")  # SQLite ปิดไว้เป็นค่าเริ่มต้น ต้องเปิดเอง
        self.db.executescript(SCHEMA)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self.db.close()

    # ---------- เขียน ----------
    def save_snapshot(self, snap: Snapshot) -> int:
        """บันทึก snapshot + ผลทุกตัว → id ใหม่"""
        if snap.taken_at.tzinfo is None:
            raise ValueError("taken_at ต้องมี timezone (เช่น datetime.now(UTC))")
        with self.db:  # transaction: ครบ = commit · พังกลางทาง = rollback
            cur = self.db.execute(
                "INSERT INTO snapshots (label, taken_at, network, target) VALUES (?, ?, ?, ?)",
                (snap.label, _iso(snap.taken_at), json.dumps(snap.network, ensure_ascii=False),
                 snap.target),
            )
            sid = cur.lastrowid
            self.db.executemany(
                "INSERT INTO tool_results (snapshot_id, position, tool, target, status, summary, "
                "data, raw, duration_ms) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(sid, i, r.tool, r.target, r.status, r.summary,
                  json.dumps(r.data, ensure_ascii=False), r.raw, r.duration_ms)
                 for i, r in enumerate(snap.results)],
            )
        return sid

    # ---------- อ่าน ----------
    def get_snapshot(self, snapshot_id: int) -> Snapshot | None:
        row = self.db.execute("SELECT * FROM snapshots WHERE id = ?", (snapshot_id,)).fetchone()
        if row is None:
            return None
        results = self.db.execute(
            "SELECT * FROM tool_results WHERE snapshot_id = ? ORDER BY position", (snapshot_id,)
        ).fetchall()
        return Snapshot(
            id=row["id"], label=row["label"], taken_at=datetime.fromisoformat(row["taken_at"]),
            network=json.loads(row["network"]), target=row["target"],
            results=[
                ToolResult(tool=r["tool"], target=r["target"], status=r["status"],
                           summary=r["summary"], data=json.loads(r["data"]), raw=r["raw"],
                           duration_ms=r["duration_ms"])
                for r in results
            ],
        )

    def latest_snapshot(self, label: str) -> Snapshot | None:
        """snapshot ล่าสุดของ label นี้ (เช่น "หอ") · ไม่มี = None"""
        row = self.db.execute(
            "SELECT id FROM snapshots WHERE label = ? ORDER BY taken_at DESC, id DESC LIMIT 1",
            (label,),
        ).fetchone()
        return self.get_snapshot(row["id"]) if row else None

    def list_snapshots(self, limit: int = 20) -> list[SnapshotInfo]:
        """ใหม่สุดก่อน"""
        rows = self.db.execute(
            "SELECT id, label, taken_at, target FROM snapshots "
            "ORDER BY taken_at DESC, id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [
            SnapshotInfo(
                id=r["id"], label=r["label"], taken_at=datetime.fromisoformat(r["taken_at"]),
                target=r["target"],
                tools=[t["tool"] for t in self.db.execute(
                    "SELECT tool FROM tool_results WHERE snapshot_id = ? ORDER BY position",
                    (r["id"],))],
            )
            for r in rows
        ]


def _iso(t: datetime) -> str:
    return t.astimezone(UTC).isoformat()
