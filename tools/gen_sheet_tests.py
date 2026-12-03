#!/usr/bin/env python3
"""D5c：由 samples/sheet/*.md 首行 GT 注释生成 tests/sheet.yaml（纯标准库）。

首行格式：
<!-- GT: 表格行=16 | 删除重复=2 | 删除汇总=0 | 清洗后行数=14 | 修正=无 | 类型=订单表 -->

修正字段是 `;` 分隔的 `坐标=右值` 对，末尾可能跟一段以空格分隔的中文说明。右值三种写法：
  D16=1036 合计行已删除              -> 值 1036（必现）
  D1=1000g|1000                      -> 1000g 或 1000 任一出现即可（`|` 分隔候选，任一可接受）
  B9=置空                            -> 该坐标在样本表格里的原值不得出现在任何单元格（原值已消失）
  D1=江苏省南京市 玄武区;E1=1200     -> 期望值 江苏省南京市 玄武区（说明截断只对数字/日期/带单位数量生效）
坐标本身不参与断言；值候选用于「是否出现在某个单元格里」的存在性检查。
`置空` 的原值由生成器按坐标从样本表格正文（表头下第 N 条数据行，列 A=1）查出。

每条 test 生成 3~4 条断言：
  1) is-json
  2) javascript：rows 是非空数组、每行键集合非空、changes 是数组
  3) javascript：rows.length 严格等于 GT「清洗后行数」
  4) javascript：GT「修正」里的每个期望值都出现在 rows 的某个单元格（修正=无 时跳过）
所有 javascript 断言返回 {pass, score, reason}，reason 带实际值。

用法：python tools/gen_sheet_tests.py
幂等：输出只依赖样本首行，按文件名排序，无时间戳；解析失败立即 exit 1 并指出文件名。
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = ROOT / "samples" / "sheet"
OUT = ROOT / "tests" / "sheet.yaml"

FIRST_LINE_RE = re.compile(r"^<!--\s*GT:\s*(.*?)\s*-->\s*$")
NAME_RE = re.compile(r"^(clean|edge|adversarial)-\d+\.md$")
REQUIRED = ("表格行", "删除重复", "删除汇总", "清洗后行数", "修正", "类型")
INT_FIELDS = ("表格行", "删除重复", "删除汇总", "清洗后行数")
# 数字/日期/带单位数量：这类期望值后面若还有空格说明文字，截掉说明
VALUE_TOKEN_RE = re.compile(r"^-?\d[\d.,\-:/]*\s*(?:kg|g|千克|公斤)?$", re.IGNORECASE)
COORD_RE = re.compile(r"^([A-Z]+)(\d+)$")
SEP_CELL_RE = re.compile(r"^:?-{2,}:?$")


class GTError(Exception):
    pass


def parse_table_rows(lines) -> list:
    """取样本正文的 Markdown 表格行（跳过表头分隔行），返回单元格列表的列表。"""
    rows = []
    for ln in lines:
        s = ln.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if cells and all(SEP_CELL_RE.match(c) for c in cells):
            continue
        rows.append(cells)
    return rows


def lookup_cell(rows, coord: str):
    """按 `列字母+数据行号` 查样本表格原值；rows[0] 为表头，数据行从 1 起。"""
    m = COORD_RE.match(coord)
    if not m or len(rows) < 2:
        return None
    col = 0
    for ch in m.group(1):
        col = col * 26 + (ord(ch) - ord("A") + 1)
    idx = int(m.group(2))
    if idx < 1 or idx >= len(rows):
        return None
    cells = rows[idx]
    if col > len(cells):
        return None
    return cells[col - 1]


def split_rhs(rhs: str) -> str:
    """去掉右值后的中文说明；说明只在 `|` 分隔的每个候选都形如值/置空时才截断。"""
    rhs = rhs.strip()
    if not rhs:
        raise GTError("修正对的右值为空")
    parts = rhs.split(None, 1)
    if len(parts) == 2:
        cands = [c.strip() for c in parts[0].split("|")]
        if all(c == "置空" or VALUE_TOKEN_RE.match(c) for c in cands):
            return parts[0]
    return rhs


def parse_fix(raw_fix: str, rows) -> list:
    """`坐标=右值;...` -> [{'coord':.., 'alts':[{'kind':'value'|'blank','v':..}]}]。"""
    if raw_fix == "无":
        return []
    fixes = []
    for pair in raw_fix.split(";"):
        pair = pair.strip()
        if not pair:
            continue
        if "=" not in pair:
            raise GTError(f"修正对缺少 '='：{pair!r}")
        coord, rhs = pair.split("=", 1)
        coord = coord.strip()
        if not COORD_RE.match(coord):
            raise GTError(f"修正坐标不合法：{coord!r}")
        alts = []
        for alt in split_rhs(rhs).split("|"):
            alt = alt.strip()
            if not alt:
                raise GTError(f"修正候选为空：{pair!r}")
            if alt == "置空":
                orig = lookup_cell(rows, coord)
                if not orig:
                    raise GTError(f"置空坐标 {coord} 在样本表格里查不到原值")
                alts.append({"kind": "blank", "v": orig})
            else:
                alts.append({"kind": "value", "v": alt})
        fixes.append({"coord": coord, "alts": alts})
    return fixes


def parse_gt(path: Path) -> dict:
    with open(path, encoding="utf-8-sig") as f:
        lines = f.read().splitlines()
    if not lines:
        raise GTError("空文件")
    first = lines[0].rstrip("\r\n")
    m = FIRST_LINE_RE.match(first)
    if not m:
        raise GTError(f"首行不是 GT 注释：{first[:80]!r}")
    fields = {}
    parts = m.group(1).split("|")
    merged = []
    for part in parts:
        part = part.strip()
        key = part.split("=", 1)[0].strip() if "=" in part else None
        # 修正字段里的候选值可用 `|` 分隔，续段没有合法字段名时并回上一段
        if merged and key not in REQUIRED:
            merged[-1] = merged[-1] + "|" + part
            continue
        merged.append(part)
    for part in merged:
        if not part:
            continue
        if "=" not in part:
            raise GTError(f"字段缺少 '='：{part!r}")
        k, v = (x.strip() for x in part.split("=", 1))
        if k not in REQUIRED:
            raise GTError(f"未知字段：{k!r}")
        if k in fields:
            raise GTError(f"字段重复：{k!r}")
        if not v:
            raise GTError(f"字段为空：{k!r}")
        fields[k] = v
    missing = [k for k in REQUIRED if k not in fields]
    if missing:
        raise GTError(f"缺少字段：{','.join(missing)}")

    ints = {}
    for k in INT_FIELDS:
        if not re.fullmatch(r"\d+", fields[k]):
            raise GTError(f"{k} 不是非负整数：{fields[k]!r}")
        ints[k] = int(fields[k])

    if ints["表格行"] - ints["删除重复"] - ints["删除汇总"] != ints["清洗后行数"]:
        raise GTError(
            "恒等式不成立：%d-%d-%d=%d != 清洗后行数=%d"
            % (ints["表格行"], ints["删除重复"], ints["删除汇总"],
               ints["表格行"] - ints["删除重复"] - ints["删除汇总"],
               ints["清洗后行数"]))

    raw_fix = fields["修正"]
    fixes = parse_fix(raw_fix, parse_table_rows(lines[1:]))

    return {
        "rows": ints["表格行"],
        "dup": ints["删除重复"],
        "summary": ints["删除汇总"],
        "cleaned": ints["清洗后行数"],
        "fixes": fixes,
        "fix_raw": raw_fix,
        "type": fields["类型"],
    }


# ---------- javascript 断言 ----------

JS_PARSE = r"""let o;
try { o = JSON.parse(output); } catch (e) { return { pass: false, score: 0, reason: 'JSON.parse 失败: ' + e.message }; }
if (!o || typeof o !== 'object' || Array.isArray(o)) return { pass: false, score: 0, reason: '顶层不是 JSON 对象' };"""

JS_STRUCT = JS_PARSE + r"""
const fails = [];
if (!Array.isArray(o.rows)) fails.push('rows 不是数组');
else if (o.rows.length === 0) fails.push('rows 是空数组');
else o.rows.forEach((r, i) => {
  if (!r || typeof r !== 'object' || Array.isArray(r)) fails.push('第 ' + (i + 1) + ' 行不是对象');
  else if (Object.keys(r).length === 0) fails.push('第 ' + (i + 1) + ' 行没有任何列');
});
if (!Array.isArray(o.changes)) fails.push('changes 不是数组');
if (fails.length) return { pass: false, score: 0, reason: '结构检查失败：' + fails.join(' | ') };
return { pass: true, score: 1, reason: '结构检查通过：rows ' + o.rows.length + ' 行，changes ' + o.changes.length + ' 条' };"""

JS_ROWS = JS_PARSE + r"""
const GT_ROWS = __GT_ROWS__;
const rows = Array.isArray(o.rows) ? o.rows : [];
if (rows.length !== GT_ROWS)
  return { pass: false, score: 0, reason: 'rows 有 ' + rows.length + ' 行，GT=' + GT_ROWS };
return { pass: true, score: 1, reason: 'rows 有 ' + rows.length + ' 行，与 GT 一致' };"""

# 纯 `坐标=值` 的旧断言原样保留，保证未涉及新语法的 test 逐字节不变
JS_FIX = JS_PARSE + r"""
const GT_VALS = __GT_VALS__;
const rows = Array.isArray(o.rows) ? o.rows : [];
const cells = [];
rows.forEach(r => {
  if (r && typeof r === 'object' && !Array.isArray(r)) {
    Object.keys(r).forEach(k => cells.push(String(r[k] == null ? '' : r[k]).replace(/,/g, '')));
  }
});
const norm = v => String(v).replace(/,/g, '');
const missing = GT_VALS.filter(v => !cells.some(c => c.includes(norm(v))));
if (missing.length)
  return { pass: false, score: 0, reason: 'GT 修正值未出现在任何单元格：' + missing.join(' , ') + '；单元格样例：' + cells.slice(0, 8).join(' | ') };
return { pass: true, score: 1, reason: 'GT 修正值全部出现：' + GT_VALS.join(' , ') };"""

# 含 `a|b` 候选或 `置空` 时使用：每组任一候选满足即通过
JS_FIX_ALT = JS_PARSE + r"""
const GT_GROUPS = __GT_GROUPS__;
const rows = Array.isArray(o.rows) ? o.rows : [];
const cells = [];
rows.forEach(r => {
  if (r && typeof r === 'object' && !Array.isArray(r)) {
    Object.keys(r).forEach(k => cells.push(String(r[k] == null ? '' : r[k]).replace(/,/g, '')));
  }
});
const norm = v => String(v).replace(/,/g, '').trim();
const seen = v => cells.some(c => c.includes(norm(v)));
const fails = [];
GT_GROUPS.forEach(g => {
  const ok = g.alts.some(a => a.kind === 'blank' ? !seen(a.v) : seen(a.v));
  if (!ok) fails.push(g.coord + '=' + g.alts.map(a =>
    a.kind === 'blank' ? ('置空(原值 ' + a.v + ' 仍出现)') : a.v).join('|'));
});
if (fails.length)
  return { pass: false, score: 0, reason: 'GT 修正未满足：' + fails.join(' ; ') + '；单元格样例：' + cells.slice(0, 8).join(' | ') };
return { pass: true, score: 1, reason: 'GT 修正全部满足：' + GT_GROUPS.length + ' 组' };"""


def build_test(name: str, gt: dict) -> dict:
    stem = name[:-3]
    if gt["fixes"]:
        idesc = f"修正={len(gt['fixes'])}对"
    else:
        idesc = "修正=无"
    asserts = [
        {"type": "is-json"},
        {"type": "javascript", "value": JS_STRUCT},
        {"type": "javascript",
         "value": JS_ROWS.replace("__GT_ROWS__", str(gt["cleaned"]))},
    ]
    if gt["fixes"]:
        plain = all(len(g["alts"]) == 1 and g["alts"][0]["kind"] == "value"
                    for g in gt["fixes"])
        if plain:
            asserts.append({"type": "javascript",
                            "value": JS_FIX.replace(
                                "__GT_VALS__",
                                json.dumps([g["alts"][0]["v"] for g in gt["fixes"]],
                                           ensure_ascii=False))})
        else:
            asserts.append({"type": "javascript",
                            "value": JS_FIX_ALT.replace(
                                "__GT_GROUPS__",
                                json.dumps(gt["fixes"], ensure_ascii=False))})
    return {
        "description": f"{name} · {gt['type']} · 行数={gt['cleaned']} · {idesc}",
        "table": f"file://samples/sheet/{name}",
        "asserts": asserts,
    }


def q(s: str) -> str:
    """YAML 双引号标量（JSON 字符串即合法的 YAML 双引号标量）。"""
    return json.dumps(s, ensure_ascii=False)


def emit(tests) -> str:
    out = [
        "# tests/sheet.yaml — 由 tools/gen_sheet_tests.py 从 samples/sheet/*.md 首行 GT 注释自动生成，勿手改。",
        "# 重新生成：python tools/gen_sheet_tests.py",
        "",
    ]
    for t in tests:
        out.append(f"- description: {q(t['description'])}")
        out.append("  vars:")
        out.append(f"    table: {t['table']}")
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
    if len({t["description"] for t in tests}) != len(tests):
        print("ERROR: 生成的 description 有重复", file=sys.stderr)
        return 1
    text = emit(tests)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"OK: {len(tests)} 条 test -> {OUT.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
