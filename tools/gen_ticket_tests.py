#!/usr/bin/env python3
"""D7b：由 samples/ticket/test/*.md 首行 GT 注释生成 tests/ticket.yaml（纯标准库）。

首行格式：
<!-- GT: 类别=退款退货 | 次要诉求=无 | 关键词=下重复了,退一单 | 类型=clean -->

每条 test 的 vars：
  ticket: file://samples/ticket/test/xxx.md   （promptfoo 解析为工单全文）
  sample: xxx                                 （文件名去扩展名，供按名取样本的 provider 使用）

每条 test 生成 3~4 条断言（全部 javascript，返回 {pass, reason}）：
  1) is-json
  2) 结构：顶层对象；category 非空且在七类名单内；confidence 是 0~1 的数字；reason 非空
  3) 主类别：category 严格等于 GT「类别」，reason 里写清预测值与 GT 值
  4) 次要诉求：仅当 GT 次要诉求不为「无」时生成——secondary 字段必须包含该类别名
     （不要求完全相等，允许「退款退货（次要）」这类写法）；GT 为「无」时不生成该断言。

用法：python tools/gen_ticket_tests.py
幂等：输出只依赖样本首行，按文件名排序，无时间戳；解析失败立即 exit 1 并指出文件名。
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = ROOT / "samples" / "ticket" / "test"
OUT = ROOT / "tests" / "ticket.yaml"

CATEGORIES = ("退款退货", "物流延迟", "商品质量", "账号问题", "发票开票", "投诉建议", "其他咨询")

FIRST_LINE_RE = re.compile(r"^<!--\s*GT:\s*(.*?)\s*-->\s*$")
NAME_RE = re.compile(r"^(clean|edge|adversarial)-\d+\.md$")
REQUIRED = ("类别", "次要诉求", "关键词", "类型")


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
    if fields["类别"] not in CATEGORIES:
        raise GTError(f"类别不在七类名单内：{fields['类别']!r}")
    secondary = fields["次要诉求"]
    if secondary != "无" and secondary not in CATEGORIES:
        raise GTError(f"次要诉求既不是「无」也不在七类名单内：{secondary!r}")
    return fields


# ---------- javascript 断言（promptfoo 多行 javascript 断言按函数体执行，可用 output） ----------

JS_STRUCT = (
    "let o;\n"
    "try { o = JSON.parse(output); } catch (e) { return { pass: false, score: 0, reason: 'JSON.parse 失败: ' + e.message }; }\n"
    "if (!o || typeof o !== 'object' || Array.isArray(o)) return { pass: false, score: 0, reason: '顶层不是 JSON 对象' };\n"
    "const CATS = " + json.dumps(list(CATEGORIES), ensure_ascii=False) + ";\n"
    "const fails = [];\n"
    "const cat = typeof o.category === 'string' ? o.category.trim() : '';\n"
    "if (!cat) fails.push('category 为空');\n"
    "else if (!CATS.includes(cat)) fails.push('category「' + cat + '」不在七类名单内');\n"
    "const conf = o.confidence;\n"
    "if (typeof conf !== 'number' || !isFinite(conf)) fails.push('confidence 不是数字（' + JSON.stringify(conf) + '）');\n"
    "else if (conf < 0 || conf > 1) fails.push('confidence=' + conf + '，不在 0~1');\n"
    "const reason = typeof o.reason === 'string' ? o.reason.trim() : '';\n"
    "if (!reason) fails.push('reason 为空');\n"
    "if (fails.length) return { pass: false, score: 0, reason: '结构检查失败：' + fails.join(' | ') };\n"
    "return { pass: true, score: 1, reason: '结构检查通过：category=' + cat + '，confidence=' + conf };"
)


def js_category(gt_category: str) -> str:
    return (
        "const GT_CAT = " + json.dumps(gt_category, ensure_ascii=False) + ";\n"
        "let o;\n"
        "try { o = JSON.parse(output); } catch (e) { return { pass: false, score: 0, reason: 'JSON.parse 失败: ' + e.message }; }\n"
        "const pred = (o && typeof o.category === 'string') ? o.category.trim() : '';\n"
        "if (pred === GT_CAT) return { pass: true, score: 1, reason: '主类别正确：预测「' + pred + '」= GT「' + GT_CAT + '」' };\n"
        "return { pass: false, score: 0, reason: '主类别错误：预测「' + (pred || '空') + '」vs GT「' + GT_CAT + '」' };"
    )


def js_secondary(gt_secondary: str) -> str:
    return (
        "const GT_SEC = " + json.dumps(gt_secondary, ensure_ascii=False) + ";\n"
        "let o;\n"
        "try { o = JSON.parse(output); } catch (e) { return { pass: false, score: 0, reason: 'JSON.parse 失败: ' + e.message }; }\n"
        "const sec = (o && typeof o.secondary === 'string') ? o.secondary.trim() : '';\n"
        "if (sec.includes(GT_SEC)) return { pass: true, score: 1, reason: '次要诉求命中：secondary「' + sec + '」含 GT「' + GT_SEC + '」' };\n"
        "return { pass: false, score: 0, reason: '次要诉求缺失：secondary「' + (sec || '空') + '」不含 GT「' + GT_SEC + '」' };"
    )


def build_test(name: str, gt: dict) -> dict:
    stem = name[:-3]
    asserts = [
        {"type": "is-json"},
        {"type": "javascript", "value": JS_STRUCT},
        {"type": "javascript", "value": js_category(gt["类别"])},
    ]
    sec = gt["次要诉求"]
    if sec != "无":
        asserts.append({"type": "javascript", "value": js_secondary(sec)})
    desc = f"{name} · {gt['类型']} · {gt['类别']}"
    if sec != "无":
        desc += f" · 次要={sec}"
    return {
        "description": desc,
        "ticket": f"file://samples/ticket/test/{name}",
        "sample": stem,
        "asserts": asserts,
    }


def q(s: str) -> str:
    """YAML 双引号标量（JSON 字符串即合法的 YAML 双引号标量）。"""
    return json.dumps(s, ensure_ascii=False)


def emit(tests) -> str:
    out = [
        "# tests/ticket.yaml — 由 tools/gen_ticket_tests.py 从 samples/ticket/test/*.md 首行 GT 注释自动生成，勿手改。",
        "# 重新生成：python tools/gen_ticket_tests.py",
        "",
    ]
    for t in tests:
        out.append(f"- description: {q(t['description'])}")
        out.append("  vars:")
        out.append(f"    ticket: {t['ticket']}")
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
