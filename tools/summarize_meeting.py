#!/usr/bin/env python3
"""D29：汇总 report/d29-meeting-r{1,2,3}.json 的通过率与失败断言分类。

用法：python tools/summarize_meeting.py [r1.json r2.json ...]
默认读取 report/d29-meeting-r1..3.json，输出 report/d29-meeting-summary.json。
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT = [ROOT / "report" / f"d29-meeting-r{i}.json" for i in (1, 2, 3)]
OUT = ROOT / "report" / "d29-meeting-summary.json"


def categorize(reason: str):
    """把一条失败断言拆成 (类别, 明细) 列表。"""
    hits = []
    if "条数检查" in reason:
        hits.append(("条数", reason))
    if "必含覆盖" in reason:
        hits.append(("必含", reason))
    if "结构检查失败" in reason:
        for part in reason.split("：", 1)[-1].split(" | "):
            if "evidence_quote 长度" in part:
                hits.append(("引文", part))
            elif part.strip():
                hits.append(("结构", part))
    if "责任人检查" in reason:
        hits.append(("责任人", reason))
    if "待确认检查" in reason:
        hits.append(("责任人", reason))
    if "禁含检查" in reason:
        hits.append(("其他", reason))
    if "non_actions" in reason:
        hits.append(("其他", reason))
    if "JSON.parse 失败" in reason or "Expected output to be valid JSON" in reason or "Error:" in reason:
        hits.append(("其他", reason))
    if not hits and reason:
        hits.append(("其他", reason))
    return hits


def main(argv):
    paths = [Path(a) for a in argv[1:]] or DEFAULT
    report = {"inputs": [p.name for p in paths], "runs": {}, "anomalies": []}
    per_route_run = defaultdict(dict)
    type_counts = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    fail_cats = defaultdict(Counter)
    fail_examples = defaultdict(list)

    for p in paths:
        run = p.stem.rsplit("-r", 1)[1]
        data = json.loads(p.read_text(encoding="utf-8"))
        stats = data["results"]["stats"]
        rows = data["results"]["results"]
        routes = defaultdict(lambda: [0, 0])
        for r in rows:
            route = r["provider"]["label"]
            sample = Path(r["vars"]["transcript"].replace("\\", "/")).name
            cat = sample.split("-")[0]
            out = r.get("response", {}).get("output", "")
            ok = bool(r.get("gradingResult", {}).get("pass"))
            routes[route][1] += 1
            routes[route][0] += int(ok)
            type_counts[route][cat][1] += 1
            type_counts[route][cat][0] += int(ok)
            resp = r.get("response", {}) or {}
            if resp.get("error"):
                report["anomalies"].append({"run": run, "route": route, "sample": sample,
                                            "error": resp.get("error")})
            if not out.strip():
                report["anomalies"].append({"run": run, "route": route, "sample": sample,
                                            "error": "empty output"})
            try:
                json.loads(out)
            except Exception as e:
                report["anomalies"].append({"run": run, "route": route, "sample": sample,
                                            "error": f"JSON.parse 失败: {e}"})
            if ok:
                continue
            for c in r.get("gradingResult", {}).get("componentResults", []):
                if c.get("pass"):
                    continue
                for cat_name, detail in categorize(c.get("reason", "")):
                    fail_cats[route][cat_name] += 1
                    if len(fail_examples[(route, cat_name)]) < 8:
                        fail_examples[(route, cat_name)].append(
                            {"run": run, "sample": sample, "reason": detail})
        report["runs"][run] = {
            "stats": {k: stats.get(k) for k in ("successes", "failures", "errors")},
            "routes": {k: {"pass": v[0], "n": v[1]} for k, v in routes.items()},
        }
        for route, v in routes.items():
            per_route_run[route][run] = v

    summary = {"by_route": {}, "by_type": {}, "failures": {}}
    for route, runs in per_route_run.items():
        vals = [runs[r] for r in sorted(runs)]
        summary["by_route"][route] = {
            "per_run": [v[0] for v in vals],
            "n": vals[0][1],
            "total": sum(v[0] for v in vals),
            "mean": round(sum(v[0] for v in vals) / len(vals), 2),
            "range": max(v[0] for v in vals) - min(v[0] for v in vals),
        }
    for route, cats in type_counts.items():
        summary["by_type"][route] = {c: {"pass": v[0], "n": v[1]} for c, v in cats.items()}
    for route, c in fail_cats.items():
        summary["failures"][route] = {
            "assert_counts": dict(c),
            "examples": {k: v for (r, k), v in fail_examples.items() if r == route},
        }
    report["summary"] = summary

    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\n异常 {len(report['anomalies'])} 条")
    for a in report["anomalies"]:
        print(json.dumps(a, ensure_ascii=False))
    print(f"-> {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv))
