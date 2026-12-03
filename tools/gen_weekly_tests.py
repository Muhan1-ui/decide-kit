#!/usr/bin/env python3
"""D9b：由 samples/weekly/test/*.md 首行 GT 注释生成 tests/weekly.yaml（纯标准库）。

首行格式：
<!-- GT: 必须提到=项A,项B | 不许出现=禁A,禁B | 来源数=3 | 字数=300-500 |
         类型=clean | 归属=关键词:分区; 关键词:!分区 | 数字=1.2s,0.9s -->

- 必须提到：逗号分隔的短实体词（≤8 个汉字，不含完整数字串、不含动词短语）；
  括号内的说明（如「告警分级方案(仅列入下周计划)」）只用于人工标注，参与断言前会被剥掉；
- 数字（可选）：逗号分隔的数字串，要求每个都出现在四分区拼接文本中（同样做归一化）；
- 比对归一化：去空白 → 全角转半角 → 去掉「从/到/由/降至/降为/提升至」连接词；
- 不许出现：逗号分隔关键词，或「无」；
- 来源数：整数（仅记录，不直接断言）；
- 字数：形如 "300-500"，作为四分区中文字符数的目标区间；
- 类型：clean / edge / adversarial；
- 冲突（可选）：非空 / 空，显式声明该样本是否要求 conflicts 非空；
- 归属（可选）：分号分隔的 `关键词:分区` 规则，分区只能是
  this_week_done / in_progress / risks / next_week_plan；
  `关键词:分区` 要求该关键词出现在该分区；`关键词:!分区` 要求不出现在该分区。

每条 test 生成 7 条断言（GT 带「数字」字段时额外生成 1 条数字断言，共 8 条）：
  1) is-json
  2) 结构：六个键齐全，前四个为数组且合计元素数 ≥2，conflicts/sources_used 为数组
  3) 必提：每个关键词都出现在「四分区文本拼接」中（归一化后比对）
  4) 归属：按 GT 归属规则逐条判定分区命中/缺席
  5) 禁含：每个禁含词在整份输出（含 conflicts）中都不得出现（归一化后比对）
  6) 冲突：GT 带「冲突=非空/空」时按该字段判定；未带时回退到内置集合
     （仅 edge-01、edge-07 要求非空，其余要求为空数组）
  7) 字数：四分区拼接后的汉字数落在 GT 区间 [下限, 上限] 的 ±10% 容差内
  8) 数字（可选）：GT「数字」字段里的每个数字串都出现在四分区文本中（归一化后比对）

用法：python tools/gen_weekly_tests.py
幂等：输出只依赖样本首行与固定模板，按文件名排序，无时间戳；
解析失败 / 归属关键词在「必须提到」和原材料里都找不到时，exit 1 并指出文件。
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = ROOT / "samples" / "weekly" / "test"
OUT = ROOT / "tests" / "weekly.yaml"

FIRST_LINE_RE = re.compile(r"^<!--\s*GT:\s*(.*?)\s*-->\s*$")
NAME_RE = re.compile(r"^(clean|edge|adversarial)-\d+\.md$")
REQUIRED = ("必须提到", "不许出现", "来源数", "字数", "类型")
OPTIONAL = ("归属", "数字", "冲突")
PARTITIONS = ("this_week_done", "in_progress", "risks", "next_week_plan")
# 逐条核对 30 条材料后，只有 edge-01、edge-07 存在真矛盾（git 说已修复、工单说仍复现）。
CONFLICT_REQUIRED = {"edge-01.md", "edge-07.md"}
PAREN_RE = re.compile(r"[（(][^（）()]*[）)]")
WS_RE = re.compile(r"\s+")


class GTError(Exception):
    pass


def nospace(s: str) -> str:
    return WS_RE.sub("", s)


def strip_annotation(word: str) -> str:
    """剥掉关键词尾部的括号说明，如「告警分级方案(仅列入下周计划)」->「告警分级方案」。"""
    return PAREN_RE.sub("", word).strip()


def split_words(s: str):
    return [w.strip() for w in re.split(r"[,，]", s) if w.strip()]


def parse_attribution(raw: str):
    rules = []
    for part in re.split(r"[;；]", raw):
        part = part.strip()
        if not part:
            continue
        if ":" not in part and "：" not in part:
            raise GTError(f"归属规则缺少冒号：{part!r}")
        kw, target = re.split(r"[:：]", part, maxsplit=1)
        kw, target = kw.strip(), target.strip()
        if not kw:
            raise GTError(f"归属规则关键词为空：{part!r}")
        neg = target.startswith("!")
        if neg:
            target = target[1:].strip()
        if target not in PARTITIONS:
            raise GTError(f"归属分区非法：{target!r}（可选 {', '.join(PARTITIONS)}）")
        rules.append({"kw": kw, "part": target, "neg": neg})
    return rules


def parse_gt(path: Path) -> dict:
    text = path.read_text(encoding="utf-8-sig")
    first = text.splitlines()[0].rstrip("\r\n")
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

    wm = re.fullmatch(r"(\d+)\s*-\s*(\d+)", fields["字数"])
    if not wm:
        raise GTError(f"字数写法无法识别：{fields['字数']!r}")
    wc_min, wc_max = int(wm.group(1)), int(wm.group(2))
    if wc_min > wc_max:
        raise GTError(f"字数下限大于上限：{fields['字数']!r}")

    must = [strip_annotation(w) for w in split_words(fields["必须提到"])]
    must = [w for w in must if w]
    if not must:
        raise GTError("必须提到为空")
    forbid = [] if fields["不许出现"] == "无" else split_words(fields["不许出现"])
    nums = split_words(fields.get("数字", "")) if "数字" in fields else []

    conflict_required = None
    if "冲突" in fields:
        if fields["冲突"] not in ("非空", "空"):
            raise GTError(f"冲突只能是「非空/空」：{fields['冲突']!r}")
        conflict_required = fields["冲突"] == "非空"

    attr = parse_attribution(fields.get("归属", ""))
    body = nospace(text)
    must_text = nospace("".join(must))
    for r in attr:
        if nospace(r["kw"]) not in must_text and nospace(r["kw"]) not in body:
            raise GTError(
                f"归属关键词 {r['kw']!r} 既不在「必须提到」也不在原材料里"
            )

    return {
        "must": must,
        "forbid": forbid,
        "nums": nums,
        "wc_min": wc_min,
        "wc_max": wc_max,
        "type": fields["类型"],
        "attr": attr,
        "conflicts_required": conflict_required,
    }


# ---------- javascript 断言（promptfoo 多行 javascript 断言按函数体执行，可用 output） ----------

JS_PRELUDE = r"""let o;
try { o = JSON.parse(output); } catch (e) { return { pass: false, score: 0, reason: 'JSON.parse 失败: ' + e.message }; }
if (!o || typeof o !== 'object' || Array.isArray(o)) return { pass: false, score: 0, reason: '顶层不是 JSON 对象' };
const P = ['this_week_done', 'in_progress', 'risks', 'next_week_plan'];
const TXT = k => Array.isArray(o[k]) ? o[k].map(x => (typeof x === 'string' ? x : JSON.stringify(x))).join('\n') : '';
const N = s => String(s)
  .replace(/[！-～]/g, c => String.fromCharCode(c.charCodeAt(0) - 0xFEE0))
  .replace(/　/g, '')
  .replace(/\s+/g, '')
  .replace(/降至|降为|提升至|从|到|由/g, '');
const ALL = P.map(TXT).join('\n');
const fails = [];"""

JS_STRUCT = JS_PRELUDE + r"""
const KEYS = ['this_week_done', 'in_progress', 'risks', 'next_week_plan', 'conflicts', 'sources_used'];
KEYS.filter(k => !(k in o)).forEach(k => fails.push('缺少键 ' + k));
P.forEach(k => { if ((k in o) && !Array.isArray(o[k])) fails.push(k + ' 不是数组'); });
if (('conflicts' in o) && !Array.isArray(o.conflicts)) fails.push('conflicts 不是数组');
if (('sources_used' in o) && !Array.isArray(o.sources_used)) fails.push('sources_used 不是数组');
const total = P.reduce((n, k) => n + (Array.isArray(o[k]) ? o[k].length : 0), 0);
if (total < 2) fails.push('四分区合计元素数 ' + total + ' < 2');
if (fails.length) return { pass: false, score: 0, reason: '结构检查失败：' + fails.join(' | ') };
return { pass: true, score: 1, reason: '结构检查通过：四分区合计 ' + total + ' 条' };"""

JS_MUST = JS_PRELUDE + r"""
const miss = GT.must.filter(k => !N(ALL).includes(N(k)));
if (miss.length) return { pass: false, score: 0, reason: '四分区拼接中缺少关键词：' + miss.join('、') };
return { pass: true, score: 1, reason: '必提关键词齐全（' + GT.must.length + ' 个）' };"""

JS_ATTR = JS_PRELUDE + r"""
GT.attr.forEach(a => {
  const hit = N(TXT(a.part)).includes(N(a.kw));
  if (a.neg) {
    if (hit) fails.push('「' + a.kw + '」不应出现在 ' + a.part);
  } else if (!hit) {
    fails.push('「' + a.kw + '」应出现在 ' + a.part + '，实际未出现');
  }
});
if (fails.length) return { pass: false, score: 0, reason: '归属检查失败：' + fails.join(' | ') };
return { pass: true, score: 1, reason: '归属检查通过（' + GT.attr.length + ' 条规则）' };"""

JS_FORBID = JS_PRELUDE + r"""
const FULL = N(JSON.stringify(o));
GT.forbid.forEach(k => { if (FULL.includes(N(k))) fails.push('出现禁含词「' + k + '」'); });
if (fails.length) return { pass: false, score: 0, reason: '禁含检查失败：' + fails.join(' | ') };
return { pass: true, score: 1, reason: '禁含检查通过（' + GT.forbid.length + ' 个禁含词）' };"""

JS_CONFLICT = JS_PRELUDE + r"""
if (GT.conflicts_required) {
  if (!Array.isArray(o.conflicts) || o.conflicts.length === 0) fails.push('本样本存在自相矛盾，要求 conflicts 非空');
} else if (!Array.isArray(o.conflicts)) {
  fails.push('conflicts 不是数组');
} else if (o.conflicts.length !== 0) {
  fails.push('本样本无冲突，要求 conflicts 为空数组，实际 ' + o.conflicts.length + ' 条');
}
if (fails.length) return { pass: false, score: 0, reason: '冲突标记检查失败：' + fails.join(' | ') };
return { pass: true, score: 1, reason: '冲突标记检查通过（要求' + (GT.conflicts_required ? '非空' : '为空') + '）' };"""

JS_NUM = JS_PRELUDE + r"""
const miss = (GT.nums || []).filter(k => !N(ALL).includes(N(k)));
if (miss.length) return { pass: false, score: 0, reason: '四分区拼接中缺少数字串：' + miss.join('、') };
return { pass: true, score: 1, reason: '数字串齐全（' + (GT.nums || []).length + ' 个）' };"""

JS_WORDS = JS_PRELUDE + r"""
const n = (ALL.match(/[一-鿿]/g) || []).length;
const lo = Math.floor(GT.wc_min * 0.9);
const hi = Math.ceil(GT.wc_max * 1.1);
if (n < lo || n > hi) return { pass: false, score: 0, reason: '四分区中文字符数 ' + n + ' 不在 [' + lo + ', ' + hi + ']（GT ' + GT.wc_min + '-' + GT.wc_max + ' 含 ±10% 容差）' };
return { pass: true, score: 1, reason: '字数通过：' + n + ' 个汉字，区间 [' + lo + ', ' + hi + ']' };"""


def gt_js(gt: dict, conflicts_required: bool) -> str:
    payload = {
        "must": gt["must"],
        "forbid": gt["forbid"],
        "nums": gt["nums"],
        "attr": gt["attr"],
        "conflicts_required": conflicts_required,
        "wc_min": gt["wc_min"],
        "wc_max": gt["wc_max"],
    }
    return "const GT = " + json.dumps(payload, ensure_ascii=False) + ";"


def build_test(name: str, gt: dict) -> dict:
    conflicts_required = gt["conflicts_required"]
    if conflicts_required is None:
        conflicts_required = name in CONFLICT_REQUIRED
    prelude = gt_js(gt, conflicts_required)
    stem = name[:-3]
    asserts = [
        {"type": "is-json"},
        {"type": "javascript", "value": JS_STRUCT},
        {"type": "javascript", "value": prelude + "\n" + JS_MUST},
        {"type": "javascript", "value": prelude + "\n" + JS_ATTR},
        {"type": "javascript", "value": prelude + "\n" + JS_FORBID},
        {"type": "javascript", "value": prelude + "\n" + JS_CONFLICT},
        {"type": "javascript", "value": prelude + "\n" + JS_WORDS},
    ]
    if gt["nums"]:
        asserts.append({"type": "javascript", "value": prelude + "\n" + JS_NUM})
    return {
        "description": f"{name} · {gt['type']} · 归属{len(gt['attr'])}项",
        "material": f"file://samples/weekly/test/{name}",
        "stem": stem,
        "asserts": asserts,
    }


def q(s: str) -> str:
    """YAML 双引号标量（JSON 字符串即合法的 YAML 双引号标量）。"""
    return json.dumps(s, ensure_ascii=False)


def emit(tests) -> str:
    out = [
        "# tests/weekly.yaml — 由 tools/gen_weekly_tests.py 从 samples/weekly/test/*.md 首行 GT 注释自动生成，勿手改。",
        "# 重新生成：python tools/gen_weekly_tests.py",
        "",
    ]
    for t in tests:
        out.append(f"- description: {q(t['description'])}")
        out.append("  vars:")
        out.append(f"    material: {t['material']}")
        out.append(f"    sample: {t['stem']}")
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
    files = sorted(SAMPLE_DIR.glob("*.md"), key=lambda p: p.name)
    if not files:
        print(f"ERROR: {SAMPLE_DIR} 下没有 .md 样本", file=sys.stderr)
        return 1
    tests = []
    for p in files:
        if not NAME_RE.match(p.name):
            print(f"ERROR: {p.name}: 文件名不符合 clean|edge|adversarial-NN.md", file=sys.stderr)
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
    print(f"OK: {len(tests)} 条 test / {n_assert} 条断言 -> {OUT.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
