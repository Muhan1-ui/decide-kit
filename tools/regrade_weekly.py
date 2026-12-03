#!/usr/bin/env python3
"""D9f：用当前 tests/weekly.yaml 对三次周报跑批做统一离线重判（不重新调用模型）。

输入：report/d9-baseline-r{1,2,3}.json
输出：report/d9-regrade.json

判定方式：直接执行 tests/weekly.yaml 里的 javascript 断言（与 promptfoo 同一段代码），
is-json 用 JSON.parse 复现 promptfoo 的语义。每条原始结果逐断言比对 pass/fail，
任何「非 clean-03 必提」的翻转都会打印并以 exit 2 中止（说明重判器与 promptfoo 不一致）。

用法：python tools/regrade_weekly.py
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
YAML_PATH = ROOT / "tests" / "weekly.yaml"
REPORTS = [ROOT / "report" / f"d9-baseline-r{i}.json" for i in (1, 2, 3)]
OUT = ROOT / "report" / "d9-regrade.json"
SAMPLE_DIR = ROOT / "samples" / "weekly" / "test"
PARTITIONS = ["this_week_done", "in_progress", "risks", "next_week_plan"]


def parse_tests(path: Path):
    """解析 tests/weekly.yaml（该文件由 gen_weekly_tests.py 固定格式生成）。"""
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    tests = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.startswith("- description:"):
            i += 1
            continue
        desc = json.loads(line[len("- description:"):].strip())
        i += 1
        sample = None
        material = None
        asserts = []
        while i < len(lines) and not lines[i].startswith("- description:"):
            s = lines[i]
            if s.strip().startswith("sample:"):
                sample = s.split("sample:", 1)[1].strip()
            elif s.strip().startswith("material:"):
                material = s.split("material:", 1)[1].strip()
            elif s.strip() == "- type: is-json":
                asserts.append({"type": "is-json"})
            elif s.strip() == "- type: javascript":
                # 下一行必须是 value: |
                assert lines[i + 1].strip() == "value: |", lines[i + 1]
                i += 2
                buf = []
                while i < len(lines):
                    cur = lines[i]
                    if cur == "":
                        buf.append("")
                        i += 1
                        continue
                    if cur.startswith("        "):
                        buf.append(cur[8:])
                        i += 1
                        continue
                    break
                # 去掉尾部空行
                while buf and buf[-1] == "":
                    buf.pop()
                asserts.append({"type": "javascript", "value": "\n".join(buf)})
                continue
            i += 1
        tests.append({"description": desc, "sample": sample,
                      "material": material, "asserts": asserts})
    return tests


NODE_EVAL = r"""
const fs = require('fs');
const items = JSON.parse(fs.readFileSync(0, 'utf8'));
const out = items.map(it => it.asserts.map(a => {
  if (a.type === 'is-json') {
    try { JSON.parse(it.output); return { pass: true, score: 1, reason: 'is-json ok' }; }
    catch (e) { return { pass: false, score: 0, reason: 'Expected output to be valid JSON' }; }
  }
  try {
    const fn = new Function('output', a.value);
    const r = fn(it.output);
    if (r && typeof r === 'object' && 'pass' in r) return { pass: !!r.pass, score: r.score, reason: r.reason };
    return { pass: !!r, score: r ? 1 : 0, reason: 'bare boolean' };
  } catch (e) {
    return { pass: false, score: 0, reason: 'Error: ' + e.message };
  }
}));
process.stdout.write(JSON.stringify(out));
"""


def evaluate(items):
    node = shutil.which("node")
    if not node:
        raise SystemExit("node 不在 PATH，无法执行 javascript 断言")
    p = subprocess.run([node, "-e", NODE_EVAL], input=json.dumps(items, ensure_ascii=False),
                       capture_output=True, text=True, encoding="utf-8")
    if p.returncode != 0:
        raise SystemExit("node 执行失败：\n" + p.stderr)
    return json.loads(p.stdout)


def cjk_count(text: str) -> int:
    return sum(1 for ch in text if "一" <= ch <= "鿿")


def text_stats(output: str):
    try:
        o = json.loads(output)
    except Exception:
        return None
    parts = [o.get(k) for k in PARTITIONS]
    txt = "\n".join(
        x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)
        for k in PARTITIONS if isinstance(o, dict)
        for x in (o.get(k) if isinstance(o.get(k), list) else [])
    )
    return cjk_count(txt)


def main() -> int:
    tests = parse_tests(YAML_PATH)
    by_sample = {t["sample"]: t for t in tests}
    if len(tests) != 20:
        print(f"ERROR: tests/weekly.yaml 解析到 {len(tests)} 条 test，预期 20", file=sys.stderr)
        return 1

    report = {"generated_by": "tools/regrade_weekly.py", "yaml": "tests/weekly.yaml",
              "runs": {}, "flips": [], "detail": []}

    old_counts = {}
    new_counts = {}
    stats_words = {"weekly-fill": {}, "weekly-digest": {}}

    for rp in REPORTS:
        run = rp.stem.rsplit("-r", 1)[1]
        data = json.loads(rp.read_text(encoding="utf-8"))
        rows = data["results"]["results"]

        # 按 testIdx 绑定 yaml test（testIdx 与 tests 数组顺序一致）
        items = []
        meta = []
        for r in rows:
            sample = r["vars"]["sample"]
            assert sample in by_sample, sample
            t = by_sample[sample]
            items.append({"asserts": t["asserts"], "output": r.get("response", {}).get("output", "")})
            meta.append({"run": run, "route": r["provider"]["label"], "sample": sample,
                         "testIdx": r.get("testIdx")})

        graded = evaluate(items)

        old_pass = {}
        new_pass = {}
        for m, r, g in zip(meta, rows, graded):
            sample, route = m["sample"], m["route"]
            orig = r.get("gradingResult", {}).get("componentResults", [])
            asserts = by_sample[sample]["asserts"]
            if len(orig) != len(asserts):
                print(f"ERROR: {run}/{route}/{sample}: 原始断言数 {len(orig)} != yaml {len(asserts)}",
                      file=sys.stderr)
                return 1
            for idx, (oc, nc) in enumerate(zip(orig, g)):
                if bool(oc.get("pass")) != bool(nc["pass"]):
                    report["flips"].append({
                        "run": run, "route": route, "sample": sample, "assert_idx": idx,
                        "old": bool(oc.get("pass")), "new": bool(nc["pass"]),
                        "old_reason": oc.get("reason", ""), "new_reason": nc.get("reason", ""),
                    })
            old_case = all(bool(c.get("pass")) for c in orig)
            new_case = all(c["pass"] for c in g)
            old_pass.setdefault(route, {})[sample] = old_case
            new_pass.setdefault(route, {})[sample] = new_case

            wc = text_stats(r.get("response", {}).get("output", ""))
            if wc is not None:
                stats_words.setdefault(route, {}).setdefault(sample, {})[run] = wc

            report["detail"].append({
                "run": run, "route": route, "sample": sample,
                "old_case_pass": old_case, "new_case_pass": new_case,
                "asserts": [{"idx": i, "type": a["type"],
                             "old": bool(oc.get("pass")), "new": bool(nc["pass"]),
                             "new_reason": nc.get("reason", "")}
                            for i, (a, oc, nc) in enumerate(zip(asserts, orig, g))],
            })

        old_counts[run] = {k: sum(v.values()) for k, v in old_pass.items()}
        new_counts[run] = {k: sum(v.values()) for k, v in new_pass.items()}
        report["runs"][run] = {"old": old_counts[run], "new": new_counts[run],
                               "n": {k: len(v) for k, v in new_pass.items()}}

    # 翻转分布
    from collections import Counter
    dist = Counter((f["run"], f["route"], f["sample"], f["assert_idx"]) for f in report["flips"])
    unexpected = [f for f in report["flips"] if not (f["sample"] == "clean-03" and f["assert_idx"] == 2)]

    report["summary"] = {
        "flip_count": len(report["flips"]),
        "flip_distribution": [
            {"run": k[0], "route": k[1], "sample": k[2], "assert_idx": k[3], "count": v}
            for k, v in sorted(dist.items())
        ],
        "unexpected_flips": len(unexpected),
        "old_by_route": {route: {run: old_counts[run].get(route) for run in old_counts}
                         for route in ("weekly-fill", "weekly-digest")},
        "new_by_route": {route: {run: new_counts[run].get(route) for run in new_counts}
                         for route in ("weekly-fill", "weekly-digest")},
    }
    old_lists = {route: {run: old_counts[run][route] for run in old_counts}
                 for route in ("weekly-fill", "weekly-digest")}
    new_lists = {route: {run: new_counts[run][route] for run in new_counts}
                 for route in ("weekly-fill", "weekly-digest")}
    report["summary"]["old_by_route"] = old_lists
    report["summary"]["new_by_route"] = new_lists
    for key, lists in (("old_stats", old_lists), ("new_stats", new_lists)):
        report["summary"][key] = {
            route: {
                "per_run": [lists[route][run] for run in sorted(lists[route])],
                "total": sum(lists[route].values()),
                "mean": round(sum(lists[route].values()) / len(lists[route]), 2),
                "range": max(lists[route].values()) - min(lists[route].values()),
            } for route in lists}

    # 同输入三次篇幅极差（坏 JSON 的轮次缺席，至少 2 轮即可计算，与 d9-baseline.md 同口径）
    import statistics
    span = {}
    for route, samples in stats_words.items():
        vals = []
        for sample, runs in samples.items():
            if len(runs) >= 2:
                vals.append(max(runs.values()) - min(runs.values()))
        if vals:
            span[route] = {"n": len(vals), "mean": round(sum(vals) / len(vals), 1),
                           "median": statistics.median(vals), "max": max(vals)}
    report["summary"]["word_span"] = span
    report["summary"]["word_by_run"] = {
        route: {run: sorted(v[run] for v in samples.values() if run in v)
                for run in ("1", "2", "3")}
        for route, samples in stats_words.items()}
    report["summary"]["word_per_sample"] = stats_words

    # 重判后失败按断言类别归集（级联 = JSON.parse 失败的后续断言）
    cats = {}
    for d in report["detail"]:
        if d["new_case_pass"]:
            continue
        c = cats.setdefault(d["route"], {})
        for a in d["asserts"]:
            if a["new"]:
                continue
            reason = a["new_reason"]
            if "四分区拼接中缺少关键词" in reason:
                k = "必提"
            elif "四分区中文字符数" in reason:
                k = "字数"
            elif "冲突标记" in reason:
                k = "冲突"
            elif "Expected output to be valid JSON" in reason:
                k = "is-json"
            elif "JSON.parse 失败" in reason:
                k = "级联"
            elif "禁含检查" in reason:
                k = "禁含"
            elif "结构检查" in reason:
                k = "结构"
            elif "归属检查" in reason:
                k = "归属"
            elif "数字串" in reason:
                k = "数字"
            else:
                k = "其他"
            c[k] = c.get(k, 0) + 1
    report["summary"]["failures_by_category"] = cats

    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    s = report["summary"]
    print(f"翻转 {s['flip_count']} 条，分布 {s['flip_distribution']}，意外翻转 {s['unexpected_flips']}")
    for label in ("old_stats", "new_stats"):
        print(label, json.dumps(s[label], ensure_ascii=False))
    print("word_span", json.dumps(s["word_span"], ensure_ascii=False))
    print(f"-> {OUT.relative_to(ROOT)}")

    if unexpected:
        print("\n非 clean-03#2 的翻转（重判器与 promptfoo 不一致）：", file=sys.stderr)
        for f in unexpected:
            print(json.dumps(f, ensure_ascii=False), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
