"""SQLite 访问。"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any


class SqliteStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: sqlite3.Connection | None = None
        # 单连接跨线程复用（check_same_thread=False）必须串行化，
        # 否则并发帧（如双路环路消息同冲）会在 C 层触发 SystemError。
        self._lock = threading.RLock()

    def connect(self) -> sqlite3.Connection:
        with self._lock:
            if self._conn is None:
                conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
                conn.row_factory = sqlite3.Row
                # WAL 提升并发读写吞吐，压测下避免读者阻塞写者。
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
                self._conn = conn
            return self._conn

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self.connect().execute(sql, params)
            self.connect().commit()
            return cur

    def fetchone(self, sql: str, params: tuple[Any, ...] = ()) -> dict | None:
        with self._lock:
            row = self.connect().execute(sql, params).fetchone()
            return dict(row) if row else None

    def fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict]:
        with self._lock:
            rows = self.connect().execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
