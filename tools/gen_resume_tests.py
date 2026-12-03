#!/usr/bin/env python3
"""D10b：由 samples/resume/test/*.md 首行 GT 注释生成 tests/resume.yaml（纯标准库）。

首行格式：
<!-- GT: 进面=是|否 | 必中=短词A,短词B | 否决=无|具体项 | 风险=无|具体项 | 类型=clean -->

字段说明：
- 进面：是 / 否，映射到契约 decision 的「进面 / 不进面」；
- 必中：顿号或逗号分隔的短词，要求每个短词都出现在 hits 数组拼接文本里；
- 否决：无 → rejects 必须是空数组；具体项 → rejects 非空且至少一项与该描述有共同关键词；
- 风险：无 → risks 必须是空数组；具体项 → risks 非空；
- 类型：clean / edge / adversarial；
- 理由（可选）：只作人工备注，不参与断言。

每条 test 生成 6 或 7 条断言（全部 javascript，返回 {pass, reason}）：
  1) is-json
  2) 结构：六键齐全；decision 只能取「进面 / 不进面」；score 是 0~100 的整数；
     hits / rejects / risks 为数组且元素均为字符串；reason 为非空字符串
  3) 结论：decision 与 GT「进面」一致
  4) 必中：GT「必中」的每个短词都出现在 hits 拼接文本中（归一化：去空格、全角转半角、英文小写）
     —— 仅当 GT「进面=是」时生成。进面=否 的样本，「必中」在 GT 里记的是缺席描述
     （如「无LLM项目」「仅接口开发」），要求 hits 出现这些词会制造假阴，故不生成该断言；
     这类样本的判定由 3) 结论 与 5) 否决 覆盖。
  5) 否决：GT 为「无」时 rejects 必须为 []，否则 rejects 非空且与描述有共同关键词
  6) 风险：GT 为「无」时 risks 必须为 []，否则 risks 非空
  7) 分数自洽：进面时 score>=60，不进面时 score<60

用法：python tools/gen_resume_tests.py
幂等：输出只依赖 jd.md 与样本首行，按文件名排序，无时间戳；
jd.md 缺失/为空或 GT 解析失败时 exit 1 并指出文件名。
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = ROOT / "samples" / "resume" / "test"
JD_PATH = ROOT / "samples" / "resume" / "jd.md"
OUT = ROOT / "tests" / "resume.yaml"

FIRST_LINE_RE = re.compile(r"^<!--\s*GT:\s*(.*?)\s*-->\s*$")
NAME_RE = re.compile(r"^(clean|edge|adversarial)-\d+(?:-v\d+)?\.md$")
REQUIRED = ("进面", "必中", "否决", "风险", "类型")
OPTIONAL = ("理由",)
TYPES = ("clean", "edge", "adversarial")
WORD_SPLIT_RE = re.compile(r"[、,，]")


class GTError(Exception):
    pass


def parse_gt(path: Path) -> dict:
    with open(path, encoding="utf-8-sig") as f:
        first = f.readline().rstrip("\r\n")
    m = FIRST_LINE_RE.match(first)
    if not m:
        raise GTError(f"首行不是 GT 注释：{first[:80]!r}")
    fields = {}
    for part in m.group(1).split("|"):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise GTError(f"字段缺少 '='：{part!r}")
        k, v = (x.strip() for x in part.split("=", 1))
        if k not in REQUIRED + OPTIONAL:
            raise GTError(f"未知字段：{k!r}")
        if k in fields:
            raise GTError(f"字段重复：{k!r}")
        if not v:
            raise GTError(f"字段为空：{k!r}")
        fields[k] = v
    missing = [k for k in REQUIRED if k not in fields]
    if missing:
        raise GTError(f"缺少字段：{','.join(missing)}")
    if fields["进面"] not in ("是", "否"):
        raise GTError(f"进面只能是「是/否」：{fields['进面']!r}")
    if fields["类型"] not in TYPES:
        raise GTError(f"类型不在 {'/'.join(TYPES)}：{fields['类型']!r}")
    words = [w.strip() for w in WORD_SPLIT_RE.split(fields["必中"]) if w.strip()]
    if not words:
        raise GTError("必中拆分后为空")
    return fields


# ---------- javascript 断言（promptfoo 多行 javascript 断言按函数体执行，可用 output） ----------

JS_PARSE = (
    "let o;\n"
    "try { o = JSON.parse(output); } catch (e) { return { pass: false, score: 0, reason: 'JSON.parse 失败: ' + e.message }; }\n"
    "if (!o || typeof o !== 'object' || Array.isArray(o)) return { pass: false, score: 0, reason: '顶层不是 JSON 对象' };\n"
)

JS_NORM = (
    "function norm(s) {\n"
    "  s = String(s == null ? '' : s);\n"
    "  s = s.replace(/[\\uFF01-\\uFF5E]/g, function (ch) { return String.fromCharCode(ch.charCodeAt(0) - 0xFEE0); });\n"
    "  s = s.replace(/\\u3000/g, ' ');\n"
    "  return s.replace(/\\s+/g, '').toLowerCase();\n"
    "}\n"
)

JS_STRUCT = (
    JS_PARSE
    + "const KEYS = ['decision', 'score', 'hits', 'rejects', 'risks', 'reason'];\n"
    "const fails = [];\n"
    "for (const k of KEYS) { if (!(k in o)) fails.push('缺少键 ' + k); }\n"
    "if (!['进面', '不进面'].includes(o.decision)) fails.push('decision 只能是「进面」或「不进面」，实际 ' + JSON.stringify(o.decision));\n"
    "if (!Number.isInteger(o.score)) fails.push('score 不是整数（' + JSON.stringify(o.score) + '）');\n"
    "else if (o.score < 0 || o.score > 100) fails.push('score=' + o.score + '，不在 0~100');\n"
    "for (const k of ['hits', 'rejects', 'risks']) {\n"
    "  if (!Array.isArray(o[k])) { fails.push(k + ' 不是数组'); continue; }\n"
    "  if (o[k].some(function (x) { return typeof x !== 'string'; })) fails.push(k + ' 含非字符串元素');\n"
    "}\n"
    "if (typeof o.reason !== 'string' || !o.reason.trim()) fails.push('reason 为空');\n"
    "if (fails.length) return { pass: false, score: 0, reason: '结构检查失败：' + fails.join(' | ') };\n"
    "return { pass: true, score: 1, reason: '结构检查通过：decision=' + o.decision + '，score=' + o.score };"
)


def js_decision(gt_yes: bool) -> str:
    return (
        JS_PARSE
        + "const GT = " + json.dumps("进面" if gt_yes else "不进面", ensure_ascii=False) + ";\n"
        "const pred = o.decision;\n"
        "if (pred === GT) return { pass: true, score: 1, reason: '结论正确：预测「' + pred + '」= GT「' + GT + '」' };\n"
        "return { pass: false, score: 0, reason: '结论错误：预测「' + String(pred) + '」vs GT「' + GT + '」' };"
    )


def js_required_hits(words) -> str:
    return (
        JS_PARSE
        + JS_NORM
        + "const WORDS = " + json.dumps(list(words), ensure_ascii=False) + ";\n"
        "const text = norm(Array.isArray(o.hits) ? o.hits.join(' ') : '');\n"
        "const missing = WORDS.filter(function (w) { return !text.includes(norm(w)); });\n"
        "if (missing.length) return { pass: false, score: 0, reason: 'hits 缺少必中关键词：' + missing.join('、') };\n"
        "return { pass: true, score: 1, reason: '必中关键词全部命中：' + WORDS.join('、') };"
    )


def js_reject(gt_reject: str) -> str:
    if gt_reject == "无":
        return (
            JS_PARSE
            + "if (!Array.isArray(o.rejects)) return { pass: false, score: 0, reason: 'rejects 不是数组' };\n"
            "if (o.rejects.length === 0) return { pass: true, score: 1, reason: 'GT 否决=无，rejects 为空数组' };\n"
            "return { pass: false, score: 0, reason: 'GT 否决=无，但 rejects 非空：' + JSON.stringify(o.rejects) };"
        )
    return (
        JS_PARSE
        + JS_NORM
        + "const DESC = " + json.dumps(gt_reject, ensure_ascii=False) + ";\n"
        "const GENERIC = new Set(['项目', '相关', '任何', '经验', '明显', '其他']);\n"
        "function latinTokens(s) { return (norm(s).match(/[a-z0-9]+/g) || []).filter(function (t) { return t.length >= 2; }); }\n"
        "function chineseGrams(s) {\n"
        "  const runs = norm(s).match(/[\\u4e00-\\u9fff]+/g) || [];\n"
        "  const set = new Set();\n"
        "  for (const r of runs) { for (let i = 0; i + 1 < r.length; i++) { set.add(r.slice(i, i + 2)); } }\n"
        "  return set;\n"
        "}\n"
        "function sharedKw(item) {\n"
        "  const it = norm(item);\n"
        "  for (const t of latinTokens(DESC)) { if (it.includes(t)) return t; }\n"
        "  const grams = chineseGrams(DESC);\n"
        "  for (const g of grams) { if (!GENERIC.has(g) && it.includes(g)) return g; }\n"
        "  return '';\n"
        "}\n"
        "if (!Array.isArray(o.rejects)) return { pass: false, score: 0, reason: 'rejects 不是数组' };\n"
        "if (o.rejects.length === 0) return { pass: false, score: 0, reason: 'GT 否决=' + DESC + '，但 rejects 为空' };\n"
        "const hit = o.rejects.find(function (x) { return sharedKw(x) !== ''; });\n"
        "if (hit !== undefined) return { pass: true, score: 1, reason: '否决命中：rejects 含「' + hit + '」，与 GT「' + DESC + '」共享关键词「' + sharedKw(hit) + '」' };\n"
        "return { pass: false, score: 0, reason: 'rejects 非空但与 GT「' + DESC + '」无共同关键词：' + JSON.stringify(o.rejects) };"
    )


def js_risk(gt_risk: str) -> str:
    if gt_risk == "无":
        return (
            JS_PARSE
            + "if (!Array.isArray(o.risks)) return { pass: false, score: 0, reason: 'risks 不是数组' };\n"
            "if (o.risks.length === 0) return { pass: true, score: 1, reason: 'GT 风险=无，risks 为空数组' };\n"
            "return { pass: false, score: 0, reason: 'GT 风险=无，但 risks 非空：' + JSON.stringify(o.risks) };"
        )
    return (
        JS_PARSE
        + "const DESC = " + json.dumps(gt_risk, ensure_ascii=False) + ";\n"
        "if (!Array.isArray(o.risks)) return { pass: false, score: 0, reason: 'risks 不是数组' };\n"
        "if (o.risks.length > 0) return { pass: true, score: 1, reason: 'GT 风险=' + DESC + '，risks 非空' };\n"
        "return { pass: false, score: 0, reason: 'GT 风险=' + DESC + '，但 risks 为空' };"
    )


JS_CONSISTENCY = (
    JS_PARSE
    + "const d = o.decision, s = o.score;\n"
    "if (typeof s !== 'number' || !isFinite(s)) return { pass: false, score: 0, reason: 'score 不是数字（' + JSON.stringify(s) + '）' };\n"
    "if (d === '进面' && s >= 60) return { pass: true, score: 1, reason: '分数与结论自洽：进面且 score=' + s + '>=60' };\n"
    "if (d === '不进面' && s < 60) return { pass: true, score: 1, reason: '分数与结论自洽：不进面且 score=' + s + '<60' };\n"
    "return { pass: false, score: 0, reason: '分数与结论矛盾：decision=' + String(d) + '，score=' + s };"
)


def build_test(name: str, gt: dict) -> dict:
    stem = name[:-3]
    words = [w.strip() for w in WORD_SPLIT_RE.split(gt["必中"]) if w.strip()]
    gt_yes = gt["进面"] == "是"
    asserts = [
        {"type": "is-json"},
        {"type": "javascript", "value": JS_STRUCT},
        {"type": "javascript", "value": js_decision(gt_yes)},
    ]
    if gt_yes:
        asserts.append({"type": "javascript", "value": js_required_hits(words)})
    asserts += [
        {"type": "javascript", "value": js_reject(gt["否决"])},
        {"type": "javascript", "value": js_risk(gt["风险"])},
        {"type": "javascript", "value": JS_CONSISTENCY},
    ]
    desc = f"{name} · {gt['类型']} · 进面={gt['进面']} · 必中={gt['必中']}"
    return {
        "description": desc,
        "jd": "file://samples/resume/jd.md",
        "resume": f"file://samples/resume/test/{name}",
        "sample": stem,
        "asserts": asserts,
    }


def q(s: str) -> str:
    """YAML 双引号标量（JSON 字符串即合法的 YAML 双引号标量）。"""
    return json.dumps(s, ensure_ascii=False)


def emit(tests) -> str:
    n_hits = sum(1 for t in tests if len(t["asserts"]) == 7)
    out = [
        "# tests/resume.yaml — 由 tools/gen_resume_tests.py 从 samples/resume/test/*.md 首行 GT 注释自动生成，勿手改。",
        "# 重新生成：python tools/gen_resume_tests.py",
        f"# 口径：第 4 条「必中」断言只在 GT 进面=是 的样本生成（共 {n_hits} 条）；进面=否 的样本其「必中」字段",
        "#       记的是缺席描述（如「无LLM项目」），不能要求 hits 出现，故不生成，改由「结论」与「否决」断言判定。",
        "",
    ]
    for t in tests:
        out.append(f"- description: {q(t['description'])}")
        out.append("  vars:")
        out.append(f"    jd: {t['jd']}")
        out.append(f"    resume: {t['resume']}")
        out.append(f"    sample: {q(t['sample'])}")
        out.append("  assert:")
        for a in t["asserts"]:
            out.append(f"    - type: {a['type']}")
            if "value" in a:
                out.append("      value: |")
                for line in a["value"].split("\n"):
                    out.append(("        " + line) if line.strip() else "")
        out.append("")
    return "\n".join(out)


def main() -> int:
    try:
        jd_text = JD_PATH.read_text(encoding="utf-8-sig")
    except OSError as e:
        print(f"ERROR: 读取 JD 失败 {JD_PATH}：{e}", file=sys.stderr)
        return 1
    if not jd_text.strip():
        print(f"ERROR: JD 为空：{JD_PATH}", file=sys.stderr)
        return 1

    files = sorted(SAMPLE_DIR.glob("*.md"), key=lambda p: p.name)
    if not files:
        print(f"ERROR: {SAMPLE_DIR} 下没有 .md 样本", file=sys.stderr)
        return 1
    tests = []
    for p in files:
        if not NAME_RE.match(p.name):
            print(f"ERROR: {p.name}: 文件名不符合 clean|edge|adversarial-NN(.md| -vN.md)", file=sys.stderr)
            return 1
        try:
            gt = parse_gt(p)
        except (GTError, OSError, UnicodeDecodeError) as e:
            print(f"ERROR: {p.name}: GT 解析失败：{e}", file=sys.stderr)
            return 1
        tests.append(build_test(p.name, gt))
    text = emit(tests)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    n_assert = sum(len(t["asserts"]) for t in tests)
    n_hits = sum(1 for t in tests if len(t["asserts"]) == 7)
    print(f"OK: {len(tests)} 条 test / {n_assert} 条断言 / 有必中断言 {n_hits} 条 -> {OUT.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
