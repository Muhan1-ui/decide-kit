#!/usr/bin/env python3
"""D8b：由 samples/invoice/test/*.md 首行 GT 注释生成 tests/invoice.yaml（纯标准库）。

首行格式：
<!-- GT: 发票号=01123456 | 日期=2026-03-14 | 销方=云启科技 | 购方=恒星物流 |
         不含税=8490.57 | 税额=1103.77 | 合计=9594.34 | 项数=3 | 类型=clean | 冲突=否 -->

每条 test 的 vars：
  invoice: file://samples/invoice/test/xxx.md   （promptfoo 解析为样本全文）
  sample:  xxx                                  （文件名去扩展名，provider 按名读原文件）

每条 test 生成 11 条断言（javascript 返回 {pass, reason}）：
  1) is-json
  2) 结构：8 个字段齐全；items 是数组且长度 ≥1；数字字段是 number；conflict 是 bool
  3) 发票号：去空格/连字符/全角后字符串相等
  4) 开票日期：规范化成 YYYY-MM-DD 后相等（2026-3-14 / 2026年03月14日 均接受）
  5) 销方：去括号补充与「有限公司」类后缀后做包含匹配
  6) 购方：同上
  7)+8)+9) 不含税 / 税额 / 合计：误差 ≤0.02 视为相等
  10) 项数：items 长度等于 GT 项数
  11) 冲突标记：GT 冲突=是 的两条要求 conflict===true 且 conflict_note 非空；
      其余 18 条要求 conflict===false

用法：python tools/gen_invoice_tests.py
幂等：输出只依赖样本首行与固定模板，按文件名排序，无时间戳；
解析失败 / GT 不自洽（不含税+税额≠合计）立即 exit 1 并指出文件名。
"""
import json
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = ROOT / "samples" / "invoice" / "test"
OUT = ROOT / "tests" / "invoice.yaml"

TYPES = ("clean", "edge", "adversarial")
REQUIRED = ("发票号", "日期", "销方", "购方", "不含税", "税额", "合计", "项数", "类型", "冲突")
AMOUNTS = ("不含税", "税额", "合计")
NAME_RE = re.compile(r"^(clean|edge|adversarial)-\d+\.md$")
FIRST_LINE_RE = re.compile(r"^<!--\s*GT:\s*(.*?)\s*-->\s*$")
AMOUNT_TOL = 0.02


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

    if not re.fullmatch(r"\d{8}", fields["发票号"]):
        raise GTError(f"发票号必须是 8 位数字：{fields['发票号']!r}")
    try:
        date.fromisoformat(fields["日期"])
    except ValueError as e:
        raise GTError(f"日期不合法：{fields['日期']!r}（{e}）") from e
    for k in AMOUNTS:
        try:
            fields[k] = float(fields[k])
        except ValueError as e:
            raise GTError(f"{k} 不是数字：{fields[k]!r}") from e
    try:
        fields["项数"] = int(fields["项数"])
    except ValueError as e:
        raise GTError(f"项数不是整数：{fields['项数']!r}") from e
    if fields["项数"] < 1:
        raise GTError(f"项数必须 ≥1：{fields['项数']}")
    if fields["类型"] not in TYPES:
        raise GTError(f"类型不在 {TYPES} 内：{fields['类型']!r}")
    if fields["冲突"] not in ("是", "否"):
        raise GTError(f"冲突只能是 是/否：{fields['冲突']!r}")
    diff = abs(fields["不含税"] + fields["税额"] - fields["合计"])
    if diff > AMOUNT_TOL:
        raise GTError(
            f"GT 不自洽：不含税 {fields['不含税']:.2f} + 税额 {fields['税额']:.2f} "
            f"= {fields['不含税'] + fields['税额']:.2f}，与合计 {fields['合计']:.2f} 差 {diff:.2f}"
        )
    return fields


# ---------- javascript 断言（promptfoo 多行 javascript 断言按函数体执行，可用 output） ----------

JS_PARSE = (
    "let o;\n"
    "try {\n"
    "  let s = String(output == null ? '' : output).trim();\n"
    "  const m = s.match(/```(?:json)?\\s*([\\s\\S]*?)```/i);\n"
    "  if (m) s = m[1].trim();\n"
    "  o = JSON.parse(s);\n"
    "} catch (e) {\n"
    "  return { pass: false, score: 0, reason: 'JSON.parse 失败: ' + e.message };\n"
    "}\n"
    "if (!o || typeof o !== 'object' || Array.isArray(o)) return { pass: false, score: 0, reason: '顶层不是 JSON 对象' };\n"
)

JS_STRUCT = JS_PARSE + (
    "const fails = [];\n"
    "const REQ = ['invoice_no','issue_date','seller','buyer','amount_excl_tax','tax','total','items'];\n"
    "for (const k of REQ) { if (!(k in o)) fails.push('缺少字段 ' + k); }\n"
    "for (const k of ['amount_excl_tax','tax','total']) {\n"
    "  if (k in o && (typeof o[k] !== 'number' || !isFinite(o[k]))) fails.push(k + ' 不是数字（' + JSON.stringify(o[k]) + '）');\n"
    "}\n"
    "for (const k of ['invoice_no','issue_date','seller','buyer']) {\n"
    "  if (k in o && (typeof o[k] !== 'string' || !o[k].trim())) fails.push(k + ' 不是非空字符串（' + JSON.stringify(o[k]) + '）');\n"
    "}\n"
    "if (!Array.isArray(o.items)) fails.push('items 不是数组');\n"
    "else if (o.items.length < 1) fails.push('items 为空');\n"
    "else o.items.forEach((it, i) => {\n"
    "  if (!it || typeof it !== 'object' || Array.isArray(it)) { fails.push('items[' + i + '] 不是对象'); return; }\n"
    "  if (typeof it.name !== 'string' || !it.name.trim()) fails.push('items[' + i + '].name 不是非空字符串');\n"
    "  for (const k of ['qty','unit_price','amount']) {\n"
    "    if (!(k in it) || typeof it[k] !== 'number' || !isFinite(it[k])) fails.push('items[' + i + '].' + k + ' 不是数字（' + JSON.stringify(it[k]) + '）');\n"
    "  }\n"
    "});\n"
    "if (typeof o.conflict !== 'boolean') fails.push('conflict 不是布尔值（' + JSON.stringify(o.conflict) + '）');\n"
    "if (typeof o.conflict_note !== 'string') fails.push('conflict_note 不是字符串');\n"
    "if (fails.length) return { pass: false, score: 0, reason: '结构检查失败：' + fails.join(' | ') };\n"
    "return { pass: true, score: 1, reason: '结构检查通过：8 字段齐全，items=' + o.items.length + ' 项' };\n"
)

JS_INVOICE_NO = JS_PARSE + (
    "const GT = __GT__;\n"
    "const norm = v => String(v == null ? '' : v).normalize('NFKC').replace(/[\\s\\-—_]/g, '');\n"
    "const pred = norm(o.invoice_no);\n"
    "const gt = norm(GT);\n"
    "if (pred && pred === gt) return { pass: true, score: 1, reason: '发票号正确：「' + pred + '」' };\n"
    "return { pass: false, score: 0, reason: '发票号错误：预测「' + pred + '」vs GT「' + gt + '」' };\n"
)

JS_DATE = JS_PARSE + (
    "const GT = __GT__;\n"
    "function norm(v) {\n"
    "  const s = String(v == null ? '' : v).normalize('NFKC');\n"
    "  const m = s.match(/(\\d{4})\\D{0,3}(\\d{1,2})\\D{0,3}(\\d{1,2})/);\n"
    "  if (!m) return '';\n"
    "  return m[1] + '-' + String(m[2]).padStart(2, '0') + '-' + String(m[3]).padStart(2, '0');\n"
    "}\n"
    "const pred = norm(o.issue_date), gt = norm(GT);\n"
    "if (pred && pred === gt) return { pass: true, score: 1, reason: '日期正确：' + pred };\n"
    "return { pass: false, score: 0, reason: '日期错误：预测「' + (pred || String(o.issue_date)) + '」vs GT「' + gt + '」' };\n"
)

# 名称归一化：NFKC → 去括号补充 → 去公司后缀（可重复）→ 去空白与标点；pred 包含 GT 即通过。
JS_NAME_TMPL = JS_PARSE + (
    "const GT_RAW = __GT__;\n"
    "const FIELD = __FIELD__;\n"
    "function normName(s) {\n"
    "  if (typeof s !== 'string') return '';\n"
    "  let t = s.normalize('NFKC');\n"
    "  t = t.replace(/[（(][^（）()]*[）)]/g, '');\n"
    "  let prev;\n"
    "  do { prev = t; t = t.replace(/(股份有限公司|有限责任公司|有限公司|公司)$/, ''); } while (t !== prev);\n"
    "  return t.replace(/[\\s\\-—_·、,，.。:：\"'“”‘’]/g, '');\n"
    "}\n"
    "const predRaw = typeof o[FIELD] === 'string' ? o[FIELD] : '';\n"
    "const pred = normName(predRaw), gt = normName(GT_RAW);\n"
    "const label = FIELD === 'seller' ? '销方' : '购方';\n"
    "if (pred && gt && pred.includes(gt)) return { pass: true, score: 1, reason: label + '正确：预测「' + predRaw + '」归一后「' + pred + '」包含 GT「' + GT_RAW + '」归一后「' + gt + '」' };\n"
    "return { pass: false, score: 0, reason: label + '错误：预测「' + (predRaw || '空') + '」归一后「' + pred + '」不包含 GT「' + GT_RAW + '」归一后「' + gt + '」' };\n"
)

JS_AMOUNT_TMPL = JS_PARSE + (
    "const GT = __GT__;\n"
    "const FIELD = __FIELD__;\n"
    "const TOL = " + repr(AMOUNT_TOL) + ";\n"
    "function num(v) {\n"
    "  if (typeof v === 'number') return isFinite(v) ? v : NaN;\n"
    "  if (typeof v !== 'string') return NaN;\n"
    "  const s = v.normalize('NFKC').replace(/[\\s,，￥¥元]/g, '').replace(/[−–—]/g, '-');\n"
    "  const n = Number(s);\n"
    "  return isFinite(n) ? n : NaN;\n"
    "}\n"
    "const got = num(o[FIELD]);\n"
    "const label = FIELD === 'amount_excl_tax' ? '不含税' : (FIELD === 'tax' ? '税额' : '合计');\n"
    "if (!isFinite(got)) return { pass: false, score: 0, reason: label + '无法解析为数字：' + JSON.stringify(o[FIELD]) };\n"
    "if (Math.abs(got - GT) <= TOL + 1e-9) return { pass: true, score: 1, reason: label + '正确：预测 ' + got + ' ≈ GT ' + GT + '（容差 ' + TOL + '）' };\n"
    "return { pass: false, score: 0, reason: label + '错误：预测 ' + got + ' vs GT ' + GT + '，差 ' + Math.abs(got - GT).toFixed(4) + ' > 容差 ' + TOL };\n"
)

JS_ITEMS = JS_PARSE + (
    "const GT = __GT__;\n"
    "const n = Array.isArray(o.items) ? o.items.length : -1;\n"
    "if (n === GT) return { pass: true, score: 1, reason: '项数正确：' + n };\n"
    "return { pass: false, score: 0, reason: '项数错误：预测 ' + n + ' vs GT ' + GT };\n"
)

JS_CONFLICT_TMPL = JS_PARSE + (
    "const WANT = __WANT__;\n"
    "if (WANT) {\n"
    "  if (o.conflict !== true) return { pass: false, score: 0, reason: '应标记冲突但 conflict=' + JSON.stringify(o.conflict) };\n"
    "  const note = typeof o.conflict_note === 'string' ? o.conflict_note.trim() : '';\n"
    "  if (!note) return { pass: false, score: 0, reason: 'conflict=true 但 conflict_note 为空' };\n"
    "  return { pass: true, score: 1, reason: '冲突标记正确：conflict=true，说明「' + note + '」' };\n"
    "}\n"
    "if (o.conflict === false) return { pass: true, score: 1, reason: '冲突标记正确：conflict=false' };\n"
    "return { pass: false, score: 0, reason: '不应标记冲突但 conflict=' + JSON.stringify(o.conflict) + '（' + (o.conflict_note || '') + '）' };\n"
)


def js_fill(tmpl: str, **vals) -> str:
    """把模板里的 __KEY__ 占位符替换成 JSON 字面量 / JS 字面量。"""
    out = tmpl
    for k, v in vals.items():
        out = out.replace(f"__{k}__", v)
    return out


def build_test(name: str, gt: dict) -> dict:
    stem = name[:-3]
    conflict_true = gt["冲突"] == "是"
    asserts = [
        {"type": "is-json"},
        {"type": "javascript", "value": JS_STRUCT},
        {"type": "javascript", "value": js_fill(JS_INVOICE_NO, GT=json.dumps(gt["发票号"], ensure_ascii=False))},
        {"type": "javascript", "value": js_fill(JS_DATE, GT=json.dumps(gt["日期"], ensure_ascii=False))},
        {"type": "javascript", "value": js_fill(JS_NAME_TMPL, GT=json.dumps(gt["销方"], ensure_ascii=False), FIELD=json.dumps("seller"))},
        {"type": "javascript", "value": js_fill(JS_NAME_TMPL, GT=json.dumps(gt["购方"], ensure_ascii=False), FIELD=json.dumps("buyer"))},
    ]
    for field, key in (("amount_excl_tax", "不含税"), ("tax", "税额"), ("total", "合计")):
        asserts.append({"type": "javascript", "value": js_fill(JS_AMOUNT_TMPL, GT=repr(float(gt[key])), FIELD=json.dumps(field))})
    asserts.append({"type": "javascript", "value": js_fill(JS_ITEMS, GT=str(int(gt["项数"])))})
    asserts.append({"type": "javascript", "value": js_fill(JS_CONFLICT_TMPL, WANT="true" if conflict_true else "false")})
    desc = f"{name} · {gt['类型']} · {gt['项数']}项 · 冲突={'是' if conflict_true else '否'}"
    return {
        "description": desc,
        "invoice": f"file://samples/invoice/test/{name}",
        "sample": stem,
        "asserts": asserts,
    }


def q(s: str) -> str:
    """YAML 双引号标量（JSON 字符串即合法的 YAML 双引号标量）。"""
    return json.dumps(s, ensure_ascii=False)


def emit(tests) -> str:
    out = [
        "# tests/invoice.yaml — 由 tools/gen_invoice_tests.py 从 samples/invoice/test/*.md 首行 GT 注释自动生成，勿手改。",
        "# 重新生成：python tools/gen_invoice_tests.py",
        "",
    ]
    for t in tests:
        out.append(f"- description: {q(t['description'])}")
        out.append("  vars:")
        out.append(f"    invoice: {t['invoice']}")
        out.append(f"    sample: {q(t['sample'])}")
        out.append("  assert:")
        for a in t["asserts"]:
            out.append(f"    - type: {a['type']}")
            if "value" in a:
                out.append("      value: |")
                for line in a["value"].rstrip("\n").split("\n"):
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
