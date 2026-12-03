#!/usr/bin/env python3
"""D29：用新的 tests/meeting.yaml 对 D14 三轮会议输出做离线重判（不调用模型）。

输入：report/d14-meeting-r{1,2,3}.json
输出：report/d29-meeting-regrade.json

判定方式：直接执行 tests/meeting.yaml 里的 javascript 断言（与 promptfoo 同一段代码），
is-json 用 JSON.parse 复现 promptfoo 语义。逐 case 比较旧判（D14 文件自带的
gradingResult）与新判的 pass/fail，翻转按规则归因：
  条数区间 / 引文长度 / 必含覆盖 —— 期望内；
  其余（禁含 / 责任人 / 待确认 / non_actions / 结构 / JSON）—— 进 unexpected_flips。

用法：python tools/regrade_meeting.py
"""
import json
import re
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
YAML_PATH = ROOT / "tests" / "meeting.yaml"
REPORTS = [ROOT / "report" / f"d14-meeting-r{i}.json" for i in (1, 2, 3)]
OUT = ROOT / "report" / "d29-meeting-regrade.json"
EXPECTED_RULES = {"条数区间", "引文长度", "必含覆盖"}


def parse_tests(path: Path):
    """解析本生成器固定格式的 tests/meeting.yaml。"""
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
        transcript = None
        asserts = []
        while i < len(lines) and not lines[i].startswith("- description:"):
            s = lines[i]
            if s.strip().startswith("transcript:"):
                transcript = s.split("transcript:", 1)[1].strip()
            elif s.strip() == "- type: is-json":
                asserts.append({"type": "is-json"})
            elif s.strip() == "- type: javascript":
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
                while buf and buf[-1] == "":
                    buf.pop()
                asserts.append({"type": "javascript", "value": "\n".join(buf)})
                continue
            i += 1
        sample = desc.split(" · ", 1)[0]
        tests.append({"description": desc, "sample": sample,
                      "transcript": transcript, "asserts": asserts})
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


def classify_new(reason: str):
    rules = set()
    if "条数检查" in reason:
        rules.add("条数区间")
    if "必含覆盖" in reason:
        rules.add("必含覆盖")
    if "结构检查失败" in reason:
        if "evidence_quote 长度" in reason:
            rules.add("引文长度")
        if "owner 为空" in reason or "task 为空" in reason or "attendees" in reason:
            rules.add("结构")
    if "禁含检查" in reason:
        rules.add("禁含")
    if "责任人检查" in reason:
        rules.add("责任人")
    if "待确认检查" in reason:
        rules.add("待确认")
    if "non_actions" in reason:
        rules.add("non_actions")
    if "JSON.parse 失败" in reason or "Expected output to be valid JSON" in reason:
        rules.add("JSON")
    if not rules:
        rules.add("其他")
    return rules


def classify_old(reason: str):
    rules = set()
    if "evidence_quote 长度" in reason:
        rules.add("引文长度")
    if re.search(r"action_items 有 \d+ 条", reason) or "不在 GT 范围" in reason:
        rules.add("条数区间")
    if "无任何 action_item 命中必含" in reason or "末尾召回失败" in reason:
        rules.add("必含覆盖")
    if "禁含" in reason:
        rules.add("禁含")
    if "主责" in reason:
        rules.add("责任人")
    if "owner=待确认" in reason:
        rules.add("待确认")
    if "non_actions" in reason:
        rules.add("non_actions")
    if "JSON.parse 失败" in reason or "Expected output to be valid JSON" in reason:
        rules.add("JSON")
    if not rules:
        rules.add("其他")
    return rules


def main() -> int:
    tests = parse_tests(YAML_PATH)
    if len(tests) != 30:
        print(f"ERROR: 解析到 {len(tests)} 条 test，预期 30", file=sys.stderr)
        return 1
    by_sample = {t["sample"]: t for t in tests}

    report = {
        "generated_by": "tools/regrade_meeting.py",
        "yaml": "tests/meeting.yaml",
        "inputs": [rp.name for rp in REPORTS],
        "runs": {},
        "flips": [],
        "unexpected_flips": [],
        "detail": [],
    }

    for rp in REPORTS:
        run = rp.stem.rsplit("-r", 1)[1]
        data = json.loads(rp.read_text(encoding="utf-8"))
        rows = data["results"]["results"]

        items, meta = [], []
        for r in rows:
            sample = Path(r["vars"]["transcript"].replace("\\", "/")).name
            if sample not in by_sample:
                print(f"ERROR: {run}: 未知样本 {sample}", file=sys.stderr)
                return 1
            t = by_sample[sample]
            items.append({"asserts": t["asserts"], "output": r.get("response", {}).get("output", "")})
            meta.append({"run": run, "route": r["provider"]["label"], "sample": sample,
                         "row": r})

        graded = evaluate(items)
        counts = defaultdict(lambda: {"old": 0, "new": 0, "n": 0})

        for m, r, g in zip(meta, rows, graded):
            route, sample = m["route"], m["sample"]
            orig = r.get("gradingResult", {}).get("componentResults", [])
            old_pass = bool(r.get("gradingResult", {}).get("pass")) and all(bool(c.get("pass")) for c in orig)
            new_pass = all(c["pass"] for c in g)
            counts[route]["n"] += 1
            counts[route]["old"] += int(old_pass)
            counts[route]["new"] += int(new_pass)

            old_reasons = [c.get("reason", "") for c in orig if not c.get("pass")]
            new_reasons = [c.get("reason", "") for c in g if not c["pass"]]

            report["detail"].append({
                "run": run, "route": route, "sample": sample,
                "old_case_pass": old_pass, "new_case_pass": new_pass,
                "old_reasons": old_reasons, "new_reasons": new_reasons,
                "asserts": [{"idx": i, "type": a["type"], "pass": bool(c["pass"]),
                             "reason": c.get("reason", "")}
                            for i, (a, c) in enumerate(zip(by_sample[sample]["asserts"], g))],
            })

            if old_pass == new_pass:
                continue
            old_rules, new_rules = set(), set()
            for s in old_reasons:
                old_rules |= classify_old(s)
            for s in new_reasons:
                new_rules |= classify_new(s)
            rules = sorted((old_rules | new_rules) & EXPECTED_RULES)
            flip = {
                "run": run, "route": route, "sample": sample,
                "old": old_pass, "new": new_pass,
                "rules": rules,
                "old_reasons": old_reasons,
                "new_reasons": new_reasons,
            }
            report["flips"].append(flip)
            if not rules or (old_rules | new_rules) - EXPECTED_RULES:
                flip["unexpected_rules"] = sorted((old_rules | new_rules) - EXPECTED_RULES)
                report["unexpected_flips"].append(flip)

        report["runs"][run] = {route: v for route, v in counts.items()}

    # 汇总：每轮每路线、每路线三轮
    summary = {"by_run": report["runs"], "by_route": {}}
    for route in ("route-a", "route-b"):
        per = [report["runs"][run][route] for run in sorted(report["runs"])]
        summary["by_route"][route] = {
            "old": [p["old"] for p in per],
            "new": [p["new"] for p in per],
            "n": per[0]["n"],
            "old_total": sum(p["old"] for p in per),
            "new_total": sum(p["new"] for p in per),
            "old_mean": round(sum(p["old"] for p in per) / len(per), 2),
            "new_mean": round(sum(p["new"] for p in per) / len(per), 2),
            "old_range": max(p["old"] for p in per) - min(p["old"] for p in per),
            "new_range": max(p["new"] for p in per) - min(p["new"] for p in per),
        }
    summary["flip_count"] = len(report["flips"])
    summary["unexpected_count"] = len(report["unexpected_flips"])
    summary["flips_by_rule"] = dict(Counter(
        rule for f in report["flips"] for rule in f["rules"]))
    summary["flips_by_route"] = dict(Counter(f["route"] for f in report["flips"]))
    summary["new_failure_rules"] = {}
    for route in ("route-a", "route-b"):
        c = Counter()
        for d in report["detail"]:
            if d["route"] != route or d["new_case_pass"]:
                continue
            for s in d["new_reasons"]:
                for rule in classify_new(s):
                    c[rule] += 1
        summary["new_failure_rules"][route] = dict(c)
    report["summary"] = summary

    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\n翻转 {len(report['flips'])} 条，意外翻转 {len(report['unexpected_flips'])} 条")
    for f in report["flips"]:
        print(f"  {f['run']}/{f['route']}/{f['sample']}: {f['old']} -> {f['new']} "
              f"rules={f['rules']} old={f['old_reasons']} new={f['new_reasons']}")
    if report["unexpected_flips"]:
        print("\n意外翻转：", file=sys.stderr)
        for f in report["unexpected_flips"]:
            print(json.dumps(f, ensure_ascii=False), file=sys.stderr)
    print(f"-> {OUT.relative_to(ROOT)}")
    return 2 if report["unexpected_flips"] else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
