"""服务端知识只读令牌：hash 存储、可撤销、按令牌限速。"""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any


class KnowledgeTokenStore:
    """知识令牌的最小存储；明文只在创建时返回一次。"""

    def __init__(self, db_path: Path | str) -> None:
        """打开或创建令牌 SQLite 库。"""
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _conn(self) -> sqlite3.Connection:
        """返回带行工厂的连接。"""
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _init(self) -> None:
        """创建令牌表。"""
        with self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS knowledge_tokens (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    token_hash TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    revoked_at TEXT,
                    per_minute INTEGER NOT NULL DEFAULT 60
                )
                """
            )

    def create(self, name: str, *, per_minute: int = 60) -> tuple[dict[str, Any], str]:
        """签发令牌；返回记录与只出现一次的明文。"""
        token = f"kb_{secrets.token_urlsafe(32)}"
        token_id = f"kt_{secrets.token_hex(8)}"
        created = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO knowledge_tokens(id,name,token_hash,created_at,per_minute) "
                "VALUES(?,?,?,?,?)",
                (token_id, name.strip() or "knowledge", _hash(token), created, per_minute),
            )
        return {
            "id": token_id,
            "name": name,
            "created_at": created,
            "per_minute": per_minute,
            "revoked_at": None,
        }, token

    def verify(self, raw: str) -> dict[str, Any] | None:
        """校验明文令牌；撤销或未知都返回 None。"""
        if not raw:
            return None
        with self._conn() as conn:
            row = conn.execute(
                "SELECT id,name,created_at,revoked_at,per_minute FROM knowledge_tokens "
                "WHERE token_hash = ?",
                (_hash(raw),),
            ).fetchone()
        if row is None or row["revoked_at"]:
            return None
        return dict(row)

    def revoke(self, token_id: str) -> bool:
        """撤销令牌；已撤销返回 False。"""
        with self._conn() as conn:
            cursor = conn.execute(
                "UPDATE knowledge_tokens SET revoked_at=? WHERE id=? AND revoked_at IS NULL",
                (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), token_id),
            )
            return cursor.rowcount > 0

    def list(self) -> list[dict[str, Any]]:
        """列出令牌元数据，不返回 hash 或明文。"""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id,name,created_at,revoked_at,per_minute FROM knowledge_tokens "
                "ORDER BY created_at DESC"
            ).fetchall()
        return [dict(row) for row in rows]


class TokenRateLimiter:
    """进程内滑动窗口限速；多 worker 部署时应换成共享存储。"""

    def __init__(self) -> None:
        """初始化进程内滑窗状态。"""
        self._lock = threading.Lock()
        self._events: dict[str, deque[float]] = {}

    def allow(self, token_id: str, per_minute: int) -> bool:
        """记录一次请求，超过每分钟上限返回 False。"""
        now = time.monotonic()
        with self._lock:
            events = self._events.setdefault(token_id, deque())
            while events and now - events[0] > 60:
                events.popleft()
            if len(events) >= per_minute:
                return False
            events.append(now)
            return True


def _hash(raw: str) -> str:
    """令牌只落 SHA-256 摘要。"""
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def default_token_db() -> Path:
    """令牌库默认位于项目 data 目录；调用方可用环境变量覆盖。"""
    return Path.cwd() / "data" / "knowledge" / "server_tokens.db"
