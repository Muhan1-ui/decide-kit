#!/usr/bin/env python3
"""备份/恢复演练：默认全程在临时目录，不碰 demo/data 的真实库。

默认造一个 5 条记录 + 1 条审计的测试库，用 SQLite 在线 backup() 备份，
再把备份当恢复目标打开校验。只有显式给 --db / --out 才在临时目录外操作；
目标文件已存在时拒绝执行，避免误覆盖真实数据。
"""
import argparse
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from demo import store  # noqa: E402


def _backup(src_path: Path, out_path: Path) -> float:
    """在线备份（含 WAL 中未 checkpoint 的事务），返回耗时毫秒。"""
    src = sqlite3.connect(src_path)
    dst = sqlite3.connect(out_path)
    try:
        t0 = time.perf_counter()
        src.backup(dst)
        return (time.perf_counter() - t0) * 1000
    finally:
        dst.close()
        src.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="decide-kit 备份/恢复演练")
    parser.add_argument("--db", help="测试库路径（默认临时目录；已存在则拒绝）")
    parser.add_argument("--out", help="备份文件路径（默认临时目录；已存在则拒绝）")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as td:
        db = Path(args.db) if args.db else Path(td) / "decidekit.db"
        out = Path(args.out) if args.out else Path(td) / "bak.db"
        for p in (db, out):
            if p.exists():
                raise SystemExit(f"{p} 已存在，拒绝覆盖；请换一个路径")

        store.DB_PATH = str(db)
        for i in range(1, 6):
            store.upsert_record(
                "invoice",
                {
                    "id": f"drill-{i}",
                    "no": f"INV-{i:03d}",
                    "total": 100 * i,
                    "created_at": "2026-12-04T10:00:00",
                    "updated_at": "2026-12-04T10:00:00",
                },
            )
        store.append_audit(
            {
                "action": "drill",
                "eid": "drill-1",
                "role": "invoice",
                "operator": "drill",
            }
        )

        backup_ms = _backup(db, out)
        size_kb = out.stat().st_size / 1024

        # 恢复：把备份文件当成新的 DECIDEKIT_DB 打开并校验。
        t0 = time.perf_counter()
        store.DB_PATH = str(out)
        records = store.list_records("invoice")
        audits = store.list_audit(10)
        restore_ms = (time.perf_counter() - t0) * 1000

        spot = next((r for r in records if r.get("id") == "drill-3"), None)
        spot_ok = bool(
            spot
            and spot.get("no") == "INV-003"
            and spot.get("total") == 300
            and spot.get("role") == "invoice"
        )

        print(f"db={db}")
        print(f"backup={out}")
        print(f"size_kb={size_kb:.1f}")
        print(f"records={len(records)} audits={len(audits)}")
        print(f"backup_ms={backup_ms:.1f} restore_ms={restore_ms:.1f}")
        print(f"spot_check={'ok' if spot_ok else 'FAIL'}")
        if len(records) != 5 or len(audits) != 1 or not spot_ok:
            raise SystemExit("校验失败")


if __name__ == "__main__":
    main()
