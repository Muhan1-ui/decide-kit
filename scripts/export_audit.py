"""手动/cron 把 SQLite audit 表导出为 JSONL；服务运行时不会自动调用。"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from demo import store  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description="导出 audit 表为 JSONL")
    ap.add_argument(
        "--out",
        default=str(ROOT / "demo" / "data" / "audit-export.jsonl"),
        help="输出路径",
    )
    args = ap.parse_args()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    events = store.audit_events(limit=None, newest_first=False)
    with open(out, "w", encoding="utf-8") as f:
        for ev in events:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
    print(f"导出 {len(events)} 条审计 → {out}")


if __name__ == "__main__":
    main()
