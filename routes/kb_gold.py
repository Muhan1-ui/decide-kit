"""D6g 金标准 provider：按 context.vars.sample 读取 samples/kb/gold/<sample>.json 原样返回，不调模型。

用法与 routes/kb_a.py 相同，兼容两种 promptfoo 接入方式：
- exec provider：python routes/kb_gold.py <prompt> <options_json> <context_json>，stdout 即输出；
  无 argv 时从 stdin 读 JSON 对象（含 prompt / vars）。
- python provider：promptfoo 调用 call_api(prompt, options, context)，返回 {"output": ...}。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GOLD_DIR = ROOT / "samples" / "kb" / "gold"


def run(prompt: str, vars_: dict) -> str:
    sample = (vars_ or {}).get("sample")
    if not sample:
        raise RuntimeError("vars.sample 缺失，无法定位金标准答案")
    path = GOLD_DIR / f"{sample}.json"
    if not path.is_file():
        raise RuntimeError(f"金标准文件不存在：{path}")
    return path.read_text(encoding="utf-8").strip()


def call_api(prompt, options=None, context=None):
    vars_ = (context or {}).get("vars", {}) or {}
    try:
        return {"output": run(prompt, vars_)}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


def _read_input():
    if len(sys.argv) >= 2:
        prompt = sys.argv[1]
        ctx = {}
        if len(sys.argv) >= 4:
            try:
                ctx = json.loads(sys.argv[3])
            except Exception:  # noqa: BLE001
                ctx = {}
        return prompt, (ctx.get("vars") or {})
    raw = sys.stdin.buffer.read().decode("utf-8")
    obj = json.loads(raw)
    return obj.get("prompt", ""), (obj.get("vars") or {})


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    p, v = _read_input()
    try:
        sys.stdout.write(run(p, v))
    except Exception as e:  # noqa: BLE001
        sys.stdout.write("PROVIDER_ERROR: " + str(e))
