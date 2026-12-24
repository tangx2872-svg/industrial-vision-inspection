# -*- coding: utf-8 -*-
"""SQLite 持久化层。

表结构：
    batches      批次（批次号、产品、工位、创建时间、模型版本）
    items        检测记录（批次、文件指纹、工件号、图像路径、状态、得分、网格路径、时间、错误）
    review_events 复核事件（追加记录，保留历史修改）

使用内部唯一 ID 存文件，禁止用原文件名拼路径。
"""
from __future__ import annotations

import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import config

DB_PATH = config.DATA_DIR / "inspection.db"

_lock = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    config.ensure_dirs()
    with _lock, _conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS batches (
                id TEXT PRIMARY KEY,
                batch_no TEXT NOT NULL,
                product_id TEXT NOT NULL,
                product_name TEXT,
                view TEXT,
                beta REAL,
                model_version TEXT,
                status TEXT NOT NULL DEFAULT 'created',
                is_sample INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS items (
                id TEXT PRIMARY KEY,
                batch_id TEXT NOT NULL,
                work_no TEXT,
                filename TEXT,
                file_sha256 TEXT,
                image_path TEXT,
                grid_path TEXT,
                overlay_path TEXT,
                model_version TEXT,
                status TEXT NOT NULL DEFAULT 'queued',
                f0_score REAL,
                iclra_score REAL,
                feature_ms REAL,
                search_ms REAL,
                total_ms REAL,
                error TEXT,
                review_status TEXT NOT NULL DEFAULT 'pending',
                review_note TEXT,
                created_at TEXT NOT NULL,
                reviewed_at TEXT,
                FOREIGN KEY (batch_id) REFERENCES batches(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS review_events (
                id TEXT PRIMARY KEY,
                item_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                old_status TEXT,
                new_status TEXT,
                note TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_items_batch ON items(batch_id);
            CREATE INDEX IF NOT EXISTS idx_batches_created ON batches(created_at);
            """
        )


def _uid() -> str:
    return uuid.uuid4().hex


def create_batch(batch_no: str, product_id: str, product_name: str,
                 view: str, beta: float, model_version: str,
                 is_sample: bool = False) -> dict:
    bid = _uid()
    now = _now()
    with _lock, _conn() as conn:
        conn.execute(
            "INSERT INTO batches(id,batch_no,product_id,product_name,view,beta,"
            "model_version,status,is_sample,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (bid, batch_no, product_id, product_name, view, beta,
             model_version, "created", 1 if is_sample else 0, now),
        )
    return get_batch(bid)


def get_batch(bid: str) -> dict | None:
    with _conn() as conn:
        row = conn.execute("SELECT * FROM batches WHERE id=?", (bid,)).fetchone()
    return dict(row) if row else None


def list_batches() -> list[dict]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT * FROM batches ORDER BY created_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def add_item(bid: str, work_no: str | None, filename: str, sha256: str,
             image_path: str, model_version: str) -> dict:
    iid = _uid()
    now = _now()
    with _lock, _conn() as conn:
        conn.execute(
            "INSERT INTO items(id,batch_id,work_no,filename,file_sha256,image_path,"
            "model_version,status,review_status,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (iid, bid, work_no, filename, sha256, image_path,
             model_version, "queued", "pending", now),
        )
    return get_item(iid)


def get_item(iid: str) -> dict | None:
    with _conn() as conn:
        row = conn.execute("SELECT * FROM items WHERE id=?", (iid,)).fetchone()
    return dict(row) if row else None


def list_items(bid: str) -> list[dict]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT * FROM items WHERE batch_id=? ORDER BY created_at ASC", (bid,)
        ).fetchall()
    return [dict(r) for r in rows]


def set_item_status(iid: str, status: str, error: str | None = None) -> None:
    with _lock, _conn() as conn:
        conn.execute(
            "UPDATE items SET status=?, error=? WHERE id=?", (status, error, iid)
        )


def set_item_result(iid: str, f0_score: float, iclra_score: float,
                    feature_ms: float, search_ms: float, total_ms: float,
                    grid_path: str, overlay_path: str, model_version: str) -> None:
    with _lock, _conn() as conn:
        conn.execute(
            "UPDATE items SET status='done', f0_score=?, iclra_score=?, "
            "feature_ms=?, search_ms=?, total_ms=?, grid_path=?, overlay_path=?, "
            "model_version=?, error=NULL WHERE id=?",
            (f0_score, iclra_score, feature_ms, search_ms, total_ms,
             grid_path, overlay_path, model_version, iid),
        )


def set_item_review(iid: str, review_status: str, note: str | None) -> None:
    now = _now()
    old = get_item(iid)
    old_status = old["review_status"] if old else None
    with _lock, _conn() as conn:
        conn.execute(
            "UPDATE items SET review_status=?, review_note=?, reviewed_at=? WHERE id=?",
            (review_status, note, now, iid),
        )
        conn.execute(
            "INSERT INTO review_events(id,item_id,event_type,old_status,new_status,note,created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (_uid(), iid, "review", old_status, review_status, note, now),
        )


def delete_batch(bid: str) -> dict | None:
    """删除批次并同步清理对应本地文件。"""
    batch = get_batch(bid)
    if batch is None:
        return None
    items = list_items(bid)
    with _lock, _conn() as conn:
        conn.execute("DELETE FROM batches WHERE id=?", (bid,))
    for it in items:
        for key in ("image_path", "grid_path", "overlay_path"):
            p = it.get(key)
            if p:
                Path(p).unlink(missing_ok=True)
    return batch


def update_batch_status(bid: str, status: str) -> None:
    with _lock, _conn() as conn:
        conn.execute("UPDATE batches SET status=? WHERE id=?", (status, bid))


def count_items_by_review(bid: str) -> dict:
    """按复核状态统计。"""
    with _conn() as conn:
        rows = conn.execute(
            "SELECT review_status, COUNT(*) AS c FROM items WHERE batch_id=? GROUP BY review_status",
            (bid,),
        ).fetchall()
    out = {"normal": 0, "abnormal": 0, "pending": 0, "reshoot": 0}
    for r in rows:
        key = r["review_status"]
        out[key] = r["c"]
    return out


def count_items_by_status(bid: str) -> dict:
    """按推理状态统计。"""
    with _conn() as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS c FROM items WHERE batch_id=? GROUP BY status",
            (bid,),
        ).fetchall()
    return {r["status"]: r["c"] for r in rows}
