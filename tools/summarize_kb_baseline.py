"""D6d baseline 结果汇总：读取 promptfoo JSON，打印分路线/分类得分与失败明细。

用法：
    python tools/summarize_kb_baseline.py report/d6d-baseline-r1.json [...]
"""
import json
import sys
from collections import Counter, defaultdict


def category(desc):
    sid = desc.split(" · ")[0]
    if sid.startswith("clean"):
        return "clean"
    if sid.startswith("edge"):
        return "edge"
    if sid.startswith("adversarial"):
        return "adv"
    return "?"


def load(path):
    d = json.load(open(path, encoding="utf-8"))
    rows = d["results"]["results"]
    out = []
    for r in rows:
        desc = r["testCase"]["description"]
        out.append({
            "file": path,
            "sample": desc.split(" · ")[0],
            "desc": desc,
            "route": r["provider"]["label"],
            "success": bool(r["success"]),
            "output": r["response"].get("output"),
            "latencyMs": r.get("latencyMs"),
            "components": r.get("gradingResult", {}).get("componentResults", []),
        })
    return d, out


def score(rows):
    tot = Counter()
    ok = Counter()
    for r in rows:
        key = (r["route"], category(r["desc"]))
        tot[key] += 1
        ok[key] += r["success"]
        tot[(r["route"], "all")] += 1
        ok[(r["route"], "all")] += r["success"]
    return ok, tot


def main(paths):
    for p in paths:
        d, rows = load(p)
        ok, tot = score(rows)
        print(f"== {p}  ts={d['results'].get('timestamp')} dur={d['results'].get('stats',{}).get('durationMs')}ms")
        for route in ("kb-full", "kb-rag"):
            parts = " ".join(
                f"{c}={ok[(route,c)]}/{tot[(route,c)]}" for c in ("clean", "edge", "adv")
            )
            print(f"  {route}: {ok[(route,'all')]}/{tot[(route,'all')]}  ({parts})")
        print(f"  fails={sum(1 for r in rows if not r['success'])} / {len(rows)}")


if __name__ == "__main__":
    main(sys.argv[1:])
