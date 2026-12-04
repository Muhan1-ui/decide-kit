#!/usr/bin/env python3
"""生成演示访问令牌：python scripts/mint_token.py alice operator

token 只在 stdout 打印一次，写进 demo/data/tokens.json 后不再回显。
"""
import argparse
import json
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOKENS_FILE = ROOT / "demo" / "data" / "tokens.json"
ROLES = ("viewer", "operator", "admin")


def main() -> None:
    parser = argparse.ArgumentParser(description="生成 decide-kit 演示令牌")
    parser.add_argument("name", help="操作人名字，会写进审计")
    parser.add_argument("role", choices=ROLES, help="角色")
    parser.add_argument("--file", default=str(TOKENS_FILE), help="令牌文件路径")
    args = parser.parse_args()

    path = Path(args.file)
    data = {}
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise SystemExit(f"{path} 顶层不是对象，拒绝覆盖")
    token = secrets.token_urlsafe(32)
    data[token] = {"name": args.name, "role": args.role}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    print(token)


if __name__ == "__main__":
    main()
