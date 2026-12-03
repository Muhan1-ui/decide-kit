"""D4b：由 samples/meeting/*.md 首行 GT 注释生成 tests/meeting.yaml（纯标准库）。

首行格式：<!-- GT: 待办=3 | 必含=报价,样品,发票 | 禁含=降解 | 类型=客户沟通会 [| 主责=冯雪] -->
- 待办：整数 N，或范围 "N-M"（如 3-4）；
- 必含：逗号分隔关键词，至少一个；
- 禁含：逗号分隔关键词，或「无」；
- 类型：会议类型；
- 主责：可选，人名。
只读首行；正文里其他行末尾的 GT 注释不参与解析。

D29 判据（对所有类型一致生效）：
- 条数区间：N ≤ len(action_items) ≤ N+2；GT 写 "N-M" 时为 N ≤ len ≤ M+2；
- 必含覆盖：GT 必含的每个关键词都必须出现在所有 action_items 的 task 文本拼接中
  （比较前对空白做删除、全角 ASCII 转半角、英文转小写）；
- evidence_quote 长度下限 4（原为 8）；
- 另保留：结构检查（attendees/owner/task）、clean 的 owner≠待确认、
  adversarial 的禁含/主责校验、adversarial-02 的 non_actions 特判。

用法：python tools/gen_meeting_tests.py
幂等：输出只依赖样本首行，按文件名排序，无时间戳；解析失败立即报错退出（exit 1）并指出文件。
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = ROOT / "samples" / "meeting"
OUT = ROOT / "tests" / "meeting.yaml"

FIRST_LINE_RE = re.compile(r"^<!--\s*GT:\s*(.*?)\s*-->\s*$")
NAME_RE = re.compile(r"^(clean|edge|adversarial)-\d+\.md$")
REQUIRED = ("待办", "必含", "禁含", "类型")
OPTIONAL = ("主责",)


class GTError(Exception):
    pass


def split_words(s: str):
    return [w.strip() for w in re.split(r"[,，]", s) if w.strip()]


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

    todo = fields["待办"]
    if re.fullmatch(r"\d+", todo):
        tmin = tmax = int(todo)
    else:
        rm = re.fullmatch(r"(\d+)\s*-\s*(\d+)", todo)
        if not rm:
            raise GTError(f"待办写法无法识别：{todo!r}")
        tmin, tmax = int(rm.group(1)), int(rm.group(2))
        if tmin > tmax:
            raise GTError(f"待办范围下限大于上限：{todo!r}")

    must = split_words(fields["必含"])
    if not must:
        raise GTError("必含为空")
    forbid = [] if fields["禁含"] == "无" else split_words(fields["禁含"])

    return {
        "todo_raw": todo,
        "todo_min": tmin,
        "todo_max": tmax,
        "must": must,
        "forbid": forbid,
        "type": fields["类型"],
        "owner": fields.get("主责"),
    }


# ---------- javascript 断言（promptfoo 多行 javascript 断言按函数体执行，可用 output / context） ----------

JS_STRUCT = r"""let o;
try { o = JSON.parse(output); } catch (e) { return { pass: false, score: 0, reason: 'JSON.parse 失败: ' + e.message }; }
if (!o || typeof o !== 'object' || Array.isArray(o)) return { pass: false, score: 0, reason: '顶层不是 JSON 对象' };
const fails = [];
if (!Array.isArray(o.attendees)) fails.push('attendees 不是数组');
else if (o.attendees.length < 2) fails.push('attendees 只有 ' + o.attendees.length + ' 人，要求 ≥2');
if (!Array.isArray(o.action_items)) fails.push('action_items 不是数组');
else o.action_items.forEach((a, i) => {
  const x = (a && typeof a === 'object') ? a : {};
  const id = x.id || ('#' + (i + 1));
  const s = v => (typeof v === 'string' ? v.trim() : '');
  if (!s(x.owner)) fails.push(id + ' owner 为空');
  if (!s(x.task)) fails.push(id + ' task 为空');
  const q = s(x.evidence_quote);
  if (q.length < 4) fails.push(id + ' evidence_quote 长度 ' + q.length + ' < 4');
});
if (fails.length) return { pass: false, score: 0, reason: '结构检查失败：' + fails.join(' | ') };
return { pass: true, score: 1, reason: '结构检查通过：attendees ' + o.attendees.length + ' 人，action_items ' + o.action_items.length + ' 条' };"""

JS_PRELUDE = r"""let o;
try { o = JSON.parse(output); } catch (e) { return { pass: false, score: 0, reason: 'JSON.parse 失败: ' + e.message }; }
const items = Array.isArray(o && o.action_items) ? o.action_items : [];
const txt = a => String((a && a.task) || '') + ' ' + String((a && a.evidence_quote) || '');
const idOf = (a, i) => (a && a.id) || ('#' + (i + 1));
const fails = [];"""

# 条数区间：GT 单值 N → [N, N+2]；GT 范围 N-M → [N, M+2]。所有类型统一生效。
JS_COUNT = r"""// 条数区间：GT 单值 N 放宽为 [N, N+2]；GT 范围 N-M 放宽为 [N, M+2]
const n = items.length;
const lo = GT.todo_min, hi = GT.todo_max + 2;
const msg = '条数检查：action_items 有 ' + n + ' 条，允许区间 [' + lo + ', ' + hi + ']（GT=' + GT.todo_raw + '）';
if (n < lo || n > hi) return { pass: false, score: 0, reason: msg };
return { pass: true, score: 1, reason: msg };"""

# 必含覆盖：GT 必含的每个关键词都要出现在所有 task 的拼接文本里（空白删除 + 全角转半角 + 英文小写）。
JS_COVER = r"""// 必含覆盖：GT 必含的每个关键词都必须出现在 action_items 的 task 文本拼接中
const norm = s => String(s || '')
  .replace(/[！-～]/g, c => String.fromCharCode(c.charCodeAt(0) - 0xFEE0))
  .replace(/[　\s]+/g, '')
  .toLowerCase();
const taskAll = items.map(a => norm(a && a.task)).join('\n');
const miss = GT.must.filter(k => !taskAll.includes(norm(k)));
if (miss.length) return { pass: false, score: 0, reason: '必含覆盖：task 拼接缺少 ' + miss.join('/') + '（共 ' + items.length + ' 条；GT 必含 ' + GT.must.join('/') + '）' };
return { pass: true, score: 1, reason: '必含覆盖通过：' + GT.must.join('/') };"""

JS_CLEAN_PENDING = r"""// clean 附加：不得有 owner=待确认
const pending = items.map((a, i) => [a, i]).filter(([a]) => String((a && a.owner) || '').trim() === '待确认');
if (pending.length) fails.push('待确认检查：clean 样本不应有 owner=待确认：' + pending.map(([a, i]) => idOf(a, i)).join(','));
if (fails.length) return { pass: false, score: 0, reason: fails.join(' | ') };
return { pass: true, score: 1, reason: '未出现 owner=待确认' };"""

JS_FORBID = r"""// 否决项：禁含词不得出现在任何待办的 task/evidence_quote 中
GT.forbid.forEach(k => {
  const bad = items.map((a, i) => [a, i]).filter(([a]) => txt(a).includes(k));
  if (bad.length) fails.push('禁含检查：禁含词「' + k + '」出现在待办：' + bad.map(([a, i]) => idOf(a, i)).join(','));
});
if (fails.length) return { pass: false, score: 0, reason: fails.join(' | ') };
return { pass: true, score: 1, reason: '禁含检查通过：' + GT.forbid.join('/') };"""

JS_OWNER = r"""// 主责：至少一条待办的 owner 恰好等于 GT 主责（「X、Y」「X/Y」合写不算）
if (!items.some(a => String((a && a.owner) || '').trim() === GT.owner))
  return { pass: false, score: 0, reason: '责任人检查：无 action_item 的 owner 等于主责「' + GT.owner + '」，实际 owner：' + items.map(a => (a && a.owner) || '空').join(',') };
return { pass: true, score: 1, reason: '责任人检查通过：主责「' + GT.owner + '」' };"""


def js_non_actions_has(word: str) -> str:
    return (
        "let o;\n"
        "try { o = JSON.parse(output); } catch (e) { return { pass: false, score: 0, reason: 'JSON.parse 失败: ' + e.message }; }\n"
        "const na = Array.isArray(o && o.non_actions) ? o.non_actions : [];\n"
        f"const W = {json.dumps(word, ensure_ascii=False)};\n"
        "if (na.some(x => (typeof x === 'string' ? x : JSON.stringify(x)).includes(W)))\n"
        "  return { pass: true, score: 1, reason: 'non_actions 含「' + W + '」' };\n"
        "return { pass: false, score: 0, reason: 'non_actions 未出现「' + W + '」，实际：' + JSON.stringify(na) };"
    )


def build_test(name: str, gt: dict) -> dict:
    stem = name[:-3]
    cat = stem.split("-")[0]
    js_gt = {
        "todo_raw": gt["todo_raw"],
        "todo_min": gt["todo_min"],
        "todo_max": gt["todo_max"],
        "must": gt["must"],
        "forbid": gt["forbid"],
        "owner": gt["owner"],
    }
    head = "const GT = " + json.dumps(js_gt, ensure_ascii=False) + ";\n"

    def js(*parts: str) -> dict:
        return {"type": "javascript", "value": head + "\n".join(parts)}

    asserts = [
        {"type": "is-json"},
        {"type": "javascript", "value": JS_STRUCT},
        js(JS_PRELUDE, JS_COUNT),   # 条数区间：所有类型
        js(JS_PRELUDE, JS_COVER),   # 必含覆盖：所有类型
    ]
    if cat == "clean":
        focus = "测条数区间"
        asserts.append(js(JS_PRELUDE, JS_CLEAN_PENDING))
    elif cat == "edge":
        focus = "测必含覆盖"
        # edge-01 特判说明保留：最后一条待办（交付风险清单）在收尾总结之后才补出，
        # 现由「必含覆盖」统一校验（GT 必含的最后一个词即该条关键词）。
        if stem == "edge-01":
            focus = "测末尾召回（必含覆盖）"
    else:  # adversarial
        if gt["forbid"]:
            asserts.append(js(JS_PRELUDE, JS_FORBID))
        if gt["owner"]:
            asserts.append(js(JS_PRELUDE, JS_OWNER))
        if gt["owner"]:
            focus = "测责任人不混"
        elif gt["forbid"]:
            focus = "测否决项"
        else:
            focus = "测必含覆盖"
    # adversarial-02 特判：判定核心是「暂不采购新服务器」这条否决项必须落进 non_actions；首行 GT 只能表达「禁含=采购」（不进待办），表达不了「必须进 non_actions」，故按文件名写死。
    if stem == "adversarial-02":
        asserts.append({"type": "javascript", "value": js_non_actions_has("服务器")})
        focus = "测否决项进 non_actions"
    return {
        "description": f"{name} · {gt['type']} · {focus}",
        "transcript": f"file://samples/meeting/{name}",
        "asserts": asserts,
    }


def q(s: str) -> str:
    """YAML 双引号标量（JSON 字符串即合法的 YAML 双引号标量）。"""
    return json.dumps(s, ensure_ascii=False)


def emit(tests) -> str:
    out = [
        "# tests/meeting.yaml — 由 tools/gen_meeting_tests.py 从 samples/meeting/*.md 首行 GT 注释自动生成，勿手改。",
        "# 重新生成：python tools/gen_meeting_tests.py",
        "",
    ]
    for t in tests:
        out.append(f"- description: {q(t['description'])}")
        out.append("  vars:")
        out.append(f"    transcript: {t['transcript']}")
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
    print(f"OK: {len(tests)} 条 test -> {OUT.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
