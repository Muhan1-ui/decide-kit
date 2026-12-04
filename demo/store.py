"""SQLite 存储层：本模块是唯一直接使用 sqlite3 的地方。

多进程并发的正确性来自 SQLite 本身：WAL 让读写不互相阻塞，
写操作一律走 BEGIN IMMEDIATE，拿不到写锁时由 busy_timeout 排队而不是覆盖。
"""
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

DB_PATH = os.environ.get("DECIDEKIT_DB") or str(
    Path(__file__).resolve().parent / "data" / "decidekit.db"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    id TEXT PRIMARY KEY,
    role TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT,
    updated_at TEXT,
    version INTEGER DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_records_role_created
    ON records(role, created_at DESC);
CREATE TABLE IF NOT EXISTS audit (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT,
    action TEXT,
    eid TEXT,
    role TEXT,
    operator TEXT,
    detail TEXT
);
"""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=10000")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    return conn


@contextmanager
def _conn(conn=None):
    own = conn is None
    c = conn if conn is not None else connect()
    try:
        yield c
    finally:
        if own:
            c.close()


@contextmanager
def _write(conn=None):
    """所有写操作的事务边界：BEGIN IMMEDIATE ... COMMIT，失败 ROLLBACK 并原样抛出。"""
    with _conn(conn) as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise


def upsert_record(role: str, item: dict, conn=None) -> str:
    eid = str(item["id"])
    with _write(conn) as c:
        row = c.execute("SELECT 1 FROM records WHERE id = ?", (eid,)).fetchone()
        item = dict(item)
        item["role"] = role
        if row is not None and not item.get("updated_at"):
            item["updated_at"] = _now()
        c.execute(
            "INSERT INTO records(id, role, payload, created_at, updated_at, version) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET "
            "role=excluded.role, payload=excluded.payload, "
            "created_at=excluded.created_at, updated_at=excluded.updated_at, "
            "version=excluded.version",
            (
                eid,
                role,
                json.dumps(item, ensure_ascii=False),
                item.get("created_at"),
                item.get("updated_at"),
                item.get("version") or 1,
            ),
        )
    return eid


def list_records(role: str | None = None, conn=None) -> list[dict]:
    with _conn(conn) as c:
        if role is None:
            rows = c.execute(
                "SELECT payload FROM records ORDER BY created_at DESC"
            ).fetchall()
        else:
            rows = c.execute(
                "SELECT payload FROM records WHERE role = ? ORDER BY created_at DESC",
                (role,),
            ).fetchall()
    return [json.loads(r[0]) for r in rows]


def get_record(role: str, eid: str, conn=None) -> dict | None:
    with _conn(conn) as c:
        row = c.execute(
            "SELECT payload FROM records WHERE role = ? AND id = ?", (role, eid)
        ).fetchone()
    return json.loads(row[0]) if row else None


def delete_one(role: str, eid: str, conn=None) -> bool:
    with _write(conn) as c:
        cur = c.execute(
            "DELETE FROM records WHERE role = ? AND id = ?", (role, eid)
        )
        return cur.rowcount > 0


def delete_all(role: str, conn=None) -> int:
    with _write(conn) as c:
        return c.execute("DELETE FROM records WHERE role = ?", (role,)).rowcount


def purge_before(cutoff: str, conn=None) -> int:
    # ISO 字符串可直接比较；coalesce 让只有 created_at 的老记录也参与判断。
    with _write(conn) as c:
        return c.execute(
            "DELETE FROM records "
            "WHERE max(coalesce(created_at, ''), coalesce(updated_at, '')) < ?",
            (cutoff,),
        ).rowcount


def append_audit(event: dict, conn=None) -> None:
    with _write(conn) as c:
        c.execute(
            "INSERT INTO audit(ts, action, eid, role, operator, detail) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                event.get("ts") or _now(),
                event.get("action"),
                event.get("eid"),
                event.get("role"),
                event.get("operator"),
                json.dumps(event, ensure_ascii=False),
            ),
        )


def list_audit(limit: int = 50, conn=None) -> list[dict]:
    with _conn(conn) as c:
        rows = c.execute(
            "SELECT detail FROM audit ORDER BY seq DESC LIMIT ?", (limit,)
        ).fetchall()
    return [json.loads(r[0]) for r in rows]


def audit_events(limit: int | None = 50, newest_first: bool = True, conn=None) -> list[dict]:
    """按 seq 取事件；detail 解析成对象，供 /api/audit 与导出共用。"""
    order = "DESC" if newest_first else "ASC"
    sql = (
        "SELECT seq, ts, action, eid, role, operator, detail "
        f"FROM audit ORDER BY seq {order}"
    )
    params: tuple = ()
    if limit is not None:
        sql += " LIMIT ?"
        params = (limit,)
    with _conn(conn) as c:
        rows = c.execute(sql, params).fetchall()
    return [
        {
            "seq": r[0],
            "ts": r[1],
            "action": r[2],
            "eid": r[3],
            "role": r[4],
            "operator": r[5],
            "detail": json.loads(r[6]) if r[6] else {},
        }
        for r in rows
    ]


def import_audit_jsonl(path) -> int:
    """把历史 JSONL 幂等导入 audit 表；按 (ts, action, eid, operator) 判重。"""
    inserted = 0
    with _write() as c:
        with open(path, encoding="utf-8") as f:
            for raw in f:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    ev = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(ev, dict):
                    continue
                key = (ev.get("ts"), ev.get("action"), ev.get("eid"), ev.get("operator"))
                exists = c.execute(
                    "SELECT 1 FROM audit WHERE ts IS ? AND action IS ? "
                    "AND eid IS ? AND operator IS ? LIMIT 1",
                    key,
                ).fetchone()
                if exists:
                    continue
                c.execute(
                    "INSERT INTO audit(ts, action, eid, role, operator, detail) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        ev.get("ts") or _now(),
                        ev.get("action"),
                        ev.get("eid"),
                        ev.get("role"),
                        ev.get("operator"),
                        json.dumps(ev, ensure_ascii=False),
                    ),
                )
                inserted += 1
    return inserted
