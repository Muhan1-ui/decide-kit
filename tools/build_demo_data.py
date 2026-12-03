#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""D50: build demo/data/bundle.json from the real r1 batch reports.

Reads exactly:
  report/d43-invoice-r1.json   (route A / promptIdx 0)
  report/d45-resume-r1.json    (route A / promptIdx 0)
  report/d42-ticket-r1.json    (route A / promptIdx 0)

50 samples per scenario, real model outputs, real assertion outcomes.
Pile rule (from the D50 brief):
  red    = output not parseable, or the structure assertion failed / key fields missing
  yellow = a human-review assertion failed (conflict / missing hit / rejects+risks)
           or, for tickets, model confidence <= 0.90 (low confidence queue)
  green  = every assertion passed and not flagged above

Usage:
  python tools/build_demo_data.py                 # write demo/data/bundle.json
  python tools/build_demo_data.py --inject        # also inject into demo/index.html
"""
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPORTS = {
    "invoice": "report/d43-invoice-r1.json",
    "resume": "report/d45-resume-r1.json",
    "ticket": "report/d42-ticket-r1.json",
}
VAR_KEY = {"invoice": "invoice", "resume": "resume", "ticket": "ticket"}
TICKET_CONF_CUTOFF = 0.90  # 4 tickets fall at or below this in d42 r1 (0.82/0.82/0.87/0.90)


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def strip_gt_comment(text):
    return re.sub(r"^\s*<!--\s*GT:[\s\S]*?-->\s*", "", text, count=1).strip()


def strip_invoice_fence(text):
    text = strip_gt_comment(text)
    m = re.search(r"```(?:text)?\s*([\s\S]*?)```", text)
    return m.group(1).strip() if m else text


def parse_gt(text):
    m = re.search(r"<!--\s*GT:\s*([\s\S]*?)-->", text)
    if not m:
        return {}
    gt = {}
    for part in m.group(1).split("|"):
        if "=" in part:
            k, v = part.split("=", 1)
            gt[k.strip()] = v.strip()
    return gt


def parse_output(raw):
    s = str(raw or "").strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", s, re.I)
    if m:
        s = m.group(1).strip()
    try:
        obj = json.loads(s)
        return obj, None
    except Exception as e:  # noqa: BLE001
        return None, str(e)


def classify(item, scenario, output):
    """Return (pile, reasons, structural)."""
    comps = item.get("gradingResult", {}).get("componentResults", []) or []
    fails = [c for c in comps if not c.get("pass")]
    reasons = [c.get("reason") or "断言失败" for c in fails]
    structural = output is None
    human = False
    for c in fails:
        reason = c.get("reason") or ""
        assertion = (c.get("assertion") or {}).get("type", "")
        if assertion == "is-json" or "结构校验" in reason or "无法解析" in reason:
            structural = True
        else:
            human = True
    # key fields missing even if the structure assertion somehow passed
    if scenario == "invoice" and isinstance(output, dict):
        required = ["invoice_no", "issue_date", "seller", "buyer", "amount_excl_tax", "tax", "total", "items"]
        if any(k not in output or output[k] in (None, "") for k in required):
            structural = True
    if scenario == "resume" and isinstance(output, dict):
        if not isinstance(output.get("decision"), str) or "score" not in output:
            structural = True
    if scenario == "ticket" and isinstance(output, dict):
        if not output.get("category"):
            structural = True
    if structural:
        return "red", reasons, True
    if human:
        return "yellow", reasons, False
    if scenario == "ticket" and isinstance(output, dict):
        try:
            conf = float(output.get("confidence", 1))
        except (TypeError, ValueError):
            conf = 1.0
        if conf <= TICKET_CONF_CUTOFF:
            return "yellow", ["置信度 %.2f ≤ %.2f，进入人工队列" % (conf, TICKET_CONF_CUTOFF)], False
    return "green", reasons, False


def education_snippet(text):
    m = re.search(r"###\s*教育背景\s*\n+([^\n]+)", text)
    line = m.group(1) if m else ""
    line = re.sub(r"\*\*", "", line).strip()
    line = re.split(r"[。\n]", line)[0]
    return line[:46] + ("…" if len(line) > 46 else "")


def build_scenario(scenario, warnings):
    report = json.loads(read_text(os.path.join(ROOT, REPORTS[scenario])))
    items = [x for x in report["results"]["results"] if x.get("promptIdx") == 0]
    items.sort(key=lambda x: (x["vars"]["sample"].split("-")[0], x["vars"]["sample"]))
    samples = []
    jd = ""
    for it in items:
        sid = it["vars"]["sample"]
        raw_path = it["vars"][VAR_KEY[scenario]]
        path = raw_path[7:] if raw_path.startswith("file://") else raw_path
        path = path.replace("\\", "/")
        source = read_text(path)
        gt = parse_gt(source)
        output, parse_error = parse_output((it.get("response") or {}).get("output"))
        pile, reasons, structural = classify(it, scenario, output)
        if parse_error:
            warnings.append("%s/%s 输出无法解析：%s" % (scenario, sid, parse_error))
        entry = {
            "id": sid,
            "type": it.get("testCase", {}).get("description", "").split("·")[1].strip()
            if "·" in it.get("testCase", {}).get("description", "") else "",
            "pile": pile,
            "latency": it.get("latencyMs", 0),
            "assertPass": bool(it.get("success")),
            "failures": reasons,
            "gt": gt,
            "rawOutput": (it.get("response") or {}).get("output", ""),
            "output": output,
        }
        if scenario == "invoice":
            entry["input"] = strip_invoice_fence(source)
            seller = (output or {}).get("seller") or gt.get("销售", "")
            total = (output or {}).get("total") or gt.get("合计", "")
            entry["label"] = "%s · ¥%s" % (seller, total)
        elif scenario == "resume":
            entry["input"] = strip_gt_comment(source)
            entry["education"] = education_snippet(entry["input"])
            entry["label"] = "候选人 %s" % sid
            if not jd:
                jd_path = it["vars"].get("jd", "")
                if jd_path.startswith("file://"):
                    jd_path = jd_path[7:]
                jd_path = jd_path.replace("\\", "/")
                if os.path.exists(jd_path):
                    jd = strip_gt_comment(read_text(jd_path))
        else:
            entry["input"] = strip_gt_comment(source)
            summary = re.sub(r"\s+", " ", entry["input"]).strip()
            entry["label"] = summary[:40] + ("…" if len(summary) > 40 else "")
        samples.append(entry)

    counts = Counter(s["pile"] for s in samples)
    bundle = {
        "route": "A",
        "total": len(samples),
        "piles": {"green": counts["green"], "yellow": counts["yellow"], "red": counts["red"]},
        "samples": samples,
    }
    if scenario == "resume":
        decisions = Counter((s["output"] or {}).get("decision") for s in samples)
        green = [s for s in samples if s["pile"] == "green"]
        funnel = {
            "total": len(samples),
            "interview": sum(1 for s in green if (s["output"] or {}).get("decision") == "进面"),
            "pending": counts["yellow"],
            "reject": sum(1 for s in green if (s["output"] or {}).get("decision") == "不进面"),
            "modelInterview": decisions.get("进面", 0),
            "modelReject": decisions.get("不进面", 0),
        }
        bundle["funnel"] = funnel
        bundle["jd"] = jd
    if scenario == "ticket":
        confs = []
        for s in samples:
            try:
                confs.append(float((s["output"] or {}).get("confidence", 1)))
            except (TypeError, ValueError):
                pass
        bundle["stats"] = {
            "total": len(samples),
            "pending": counts["yellow"],
            "auto": counts["green"],
            "lowConfCutoff": TICKET_CONF_CUTOFF,
            "minConfidence": min(confs) if confs else None,
        }
    return bundle


def inject_html(html_path, bundle):
    html = read_text(html_path)
    start_tag = '<script id="data" type="application/json">'
    i = html.find(start_tag)
    if i < 0:
        raise SystemExit("占位标记不存在：%s" % start_tag)
    j = html.find("</script>", i)
    if j < 0:
        raise SystemExit("数据脚本未闭合")
    payload = json.dumps(bundle, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = html[: i + len(start_tag)] + payload + html[j:]
    with open(html_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(html)


def main():
    warnings = []
    bundle = {
        "generatedAt": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "source": [
            "report/d43-invoice-r1.json",
            "report/d45-resume-r1.json",
            "report/d42-ticket-r1.json",
        ],
    }
    for sc in ("invoice", "resume", "ticket"):
        bundle[sc] = build_scenario(sc, warnings)
    bundle["kpi"] = {"scenarios": 8, "samples": 50, "assertions": 1859, "cost": 1.25}

    data_dir = os.path.join(ROOT, "demo", "data")
    os.makedirs(data_dir, exist_ok=True)
    out_path = os.path.join(data_dir, "bundle.json")
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(bundle, f, ensure_ascii=False, indent=1)

    for sc in ("invoice", "resume", "ticket"):
        b = bundle[sc]
        p = b["piles"]
        line = "%s  绿 %d / 黄 %d / 红 %d  (共 %d)" % (
            {"invoice": "发票", "resume": "简历", "ticket": "工单"}[sc],
            p["green"], p["yellow"], p["red"], b["total"])
        if "funnel" in b:
            f = b["funnel"]
            line += "  → 建议面试 %d / 待定 %d / 不通过 %d（模型原始：进面 %d / 不进面 %d）" % (
                f["interview"], f["pending"], f["reject"], f["modelInterview"], f["modelReject"])
        if "stats" in b:
            line += "  → 自动 %d / 待分拣 %d（置信度 ≤ %.2f）" % (
                b["stats"]["auto"], b["stats"]["pending"], b["stats"]["lowConfCutoff"])
        print(line)

    if "--inject" in sys.argv:
        target = os.path.join(ROOT, "demo", "index.html")
        inject_html(target, bundle)
        print("已注入 %s（%.1f KB JSON）" % (target, len(json.dumps(bundle, ensure_ascii=False)) / 1024))
    else:
        print("已写入 %s" % out_path)

    for w in warnings:
        print("WARN", w)


if __name__ == "__main__":
    main()
