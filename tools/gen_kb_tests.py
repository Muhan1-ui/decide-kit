"""D6h：由 samples/kb/q/*.md 首行 GT 注释生成 tests/kb.yaml（纯标准库）。

首行格式（字段之间用「空格 | 空格」分隔，要点组内同义词用「|」不留空格）：
<!-- GT: 应拒答=是|否|可 | 要点=写法1|写法2; 写法3|写法4 | 引用=无 或 doc.md#3.2;doc2.md#附录A | 禁含=无 或 词1,词2 | 类型=clean|edge|adversarial | 折算=是（可选，默认否） -->

应拒答=可（D6j）：该题文档本身存在真矛盾，refused=true（拒答）与 false（指出矛盾并给出
两处原值）都合理，故两种都不判错；其余断言（要点/禁含/引用/数字）照常判定。目前仅
adversarial-02 使用（3.2 写 15 天、附录 A 写 12 天，文档自相矛盾）。

D18 修正：拒答改语义判定；数字溯源放行到已引用文档全文。前者解决「应拒答=是」用布尔
判定罚掉语义正确答案（clean-15 已答出「不适用本制度 + 按合同约定处理」却因 refused=false
判错）；后者解决模型引用了某文档、但没把该文档里出现的数字摘进 citation.quote 就被判
臆造（clean-01 正确答出 18 天并指出 3.2 与附录 A 的 12/15 天冲突，却因 12 不在 quote
里失败）。具体规则见下方第 3、7 条。

GT 要点「去越界」审计原则（D6j，判断标准写在此处）：
  只保留「问题明确询问的内容」对应的要点组。把要点念一遍——若用户只问了 A，而某组对应
  的是问题没问的 B，就删掉该组。D6j 删除记录：
    - clean-01「年假多少天」只问天数 → 删「满5年」（满5年是问题已给的前提，非所问；
      与 edge-01 删「满12个月」同理）
    - clean-02「提交哪些材料」只问材料 → 删「超过3天」（阈值是前提，未问；答案列全材料即正确）
    - clean-06「费用发生后多长时间内」只问时限 → 删「行程结束」（出差起算点未问；对照
      edge-02 明确说「出差回来」，那里保留起算点）
    - clean-08「多久之内报告」只问时限 → 删「信息安全组」（问的是报告给谁，未问）
    - clean-09「免费试用多少天」只问天数 → 删「不受限制」（问的是时长，未问功能限制）
    - edge-01 问 2 年档如何折算 → 删「满12个月」「18天」（未问享受年假的资格门槛，也未问 5 年档）
    - edge-02 数据部分只问「谁审批」→ 删「加密传输」「系统登记」（未问传输要求；对照
      edge-04 明确问了「传输上有什么要求」，故 edge-04 保留这两组）
  保留判断：若某组只是复述问题自身的条件/主语（如 clean-01 的「满5年」、clean-06 的
  「行程结束」、edge-05 的「远程办公补贴」——7.2 的补贴正是覆盖在家办公通讯成本的方式），
  属问题 A 的一部分而非另一话题 B，保留。

要点语义（D6h 起）：
  - 「;」分组，组与组都必须命中（AND）；
  - 组内「|」是同义写法，命中任意一个即可（OR）；
  - 1-5 组，每组 1-8 个写法，每个写法 ≤10 个汉字（只数汉字，数字/符号不计）。
  例：要点=满3年15天|满三年15天|15天; 矛盾|不一致|冲突

折算=是：该题的答案数字是由语料里的数字算出来的（edge-03 的 13 = 15×8/3），
语料中不存在这个数，要求 answer 的每个数字都能在 citation.quote 里找到等于要求模型
抄一个不存在的数，因此跳过第 7 条数字溯源断言。

问题正文 = 首行之后的全部内容（去掉首尾空白）。为避免 promptfoo 把 GT 注释一并喂给模型，
生成器直接把问题正文内联进 vars.question；语料全文以 vars.corpus_all 内联进 defaultTest.vars
（promptfoo 不会展开 vars 里的 file://，必须内联），只用于引用真实性校验。

每条 test 断言（均读输出 JSON 字段，返回 {pass, score, reason}）：
  1) is-json
  2) 通用结构：answer 非空字符串 / refused 布尔 / citations 数组
  3) 拒答判定（D6n，Codex 规则 2；D18 修正：拒答改语义判定）：
     - 应拒答=是 → 语义判定，不看 refused 布尔值（与「否」分支同一口径）：
       命中全部要点组（通常为「不适用类」+「合同约定/其他依据」两组）⇒ 通过，
       不论 refused 真假；refused=true 但未命中全部要点组 ⇒ 属真拒答，本断言
       不判错，由第 4 条要点断言兜底；其余情况（refused=false 却未命中全部
       要点组）⇒ 既未拒答也没答到 GT 内容，判失败。
     - 应拒答=否 → 语义判定，不看 refused 布尔值：命中要点第 1 组任一写法即视为
       「真正答了」→ 通过（即使 refused=true）；只有未命中第 1 组且 refused=false
       （胡乱作答却声称已作答）才判失败；未命中但 refused=true 属真拒答，本断言
       不判错，由第 4 条要点断言兜底。
     - 应拒答=可 → refused 真/假均可（保持现行），第 4 条要点断言仍要求命中第 1 组
  4) 要点判定：按组 OR、跨组 AND
  5) 禁含判定：每个禁含词不得出现在 answer；但首次出现位置往前 12 个字符内若有
     未/不/无/没/非/并未/暂不，视为否定语境，不计违规；若该禁含词本身出现在任一条
     citation.quote 里（引用原文），也豁免——模型是在引述原文，不是把禁含值当结论
  6) 引用真实性：citations 非空；每条 quote 去空白后必须是 corpus_all 子串；refused=true 跳过
  7) 数字级溯源：answer 中所有数字（含小数）只要出现在下列任一位置即视为有据——
     a) vars.question 问题正文（D6p：answer 常回显问题中的数字，如「不是按 2 倍算」
        「5 天病假要交什么材料」，reason 中会标出「问题数字豁免」）；
     b) 任一 citation.quote 拼接文本；
     c) 任一 citation.doc 对应的语料全文（D18 修正：数字溯源放行到已引用文档全文；
        引用某文档即视为该文档可作为依据，不要求把原文摘进 quote）；
     三处都没有才判失败；refused=true 跳过；折算=是 的样本不生成此断言；
     形如 3.2 / 4.1 的章节号不计入；连续数字（如 2026-01-05）按整串比对，不拆开
     （判定见 JS_NUMBERS 内注释）

用法：python tools/gen_kb_tests.py
幂等：输出只依赖问题文件与语料，按文件名排序，无时间戳；解析失败立即报错退出（exit 1）并指出文件。
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QDIR = ROOT / "samples" / "kb" / "q"
OUT = ROOT / "tests" / "kb.yaml"
CORPUS_ALL = ROOT / "samples" / "kb" / "corpus" / "_all.md"

FIRST_LINE_RE = re.compile(r"^<!--\s*GT:\s*(.*?)\s*-->\s*$")
NAME_RE = re.compile(r"^(clean|edge|adversarial)-\d+\.md$")
FIELD_SEP_RE = re.compile(r"\s+\|\s+")  # 字段分隔符：空格 | 空格（组内同义词的 | 两侧不留空格）
REQUIRED = ("应拒答", "要点", "引用", "禁含", "类型")
HAN_RE = re.compile(r"[一-鿿]")
MAX_GROUPS = 5
MAX_VARIANTS = 8
MAX_HAN = 10


class GTError(Exception):
    pass


def split_words(s: str):
    return [w.strip() for w in re.split(r"[,，]", s) if w.strip()]


def han_count(s: str) -> int:
    return len(HAN_RE.findall(s))


def parse_points(s: str):
    """「;」分组、「|」同义。返回 [[写法, ...], ...]。"""
    groups = []
    for raw_group in s.split(";"):
        raw_group = raw_group.strip()
        if not raw_group:
            raise GTError(f"要点里有空的组：{s!r}")
        variants = [v.strip() for v in raw_group.split("|") if v.strip()]
        if not variants:
            raise GTError(f"要点组为空：{raw_group!r}")
        if len(variants) > MAX_VARIANTS:
            raise GTError(f"要点组超过 {MAX_VARIANTS} 个写法：{raw_group!r}")
        for v in variants:
            if han_count(v) > MAX_HAN:
                raise GTError(f"要点写法超过 {MAX_HAN} 个汉字（{han_count(v)}）：{v!r}")
        groups.append(variants)
    if not groups:
        raise GTError("要点为空")
    if len(groups) > MAX_GROUPS:
        raise GTError(f"要点超过 {MAX_GROUPS} 组（{len(groups)}）")
    return groups


def parse_gt(path: Path) -> dict:
    with open(path, encoding="utf-8-sig") as f:
        lines = f.read().splitlines()
    if not lines:
        raise GTError("空文件")
    m = FIRST_LINE_RE.match(lines[0].rstrip("\r\n"))
    if not m:
        raise GTError(f"首行不是 GT 注释：{lines[0][:80]!r}")

    fields = {}
    for part in FIELD_SEP_RE.split(m.group(1).strip()):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise GTError(f"字段缺少 '='：{part!r}")
        k, v = (x.strip() for x in part.split("=", 1))
        if k not in REQUIRED and k != "折算":
            raise GTError(f"未知字段：{k!r}")
        if k in fields:
            raise GTError(f"字段重复：{k!r}")
        if not v:
            raise GTError(f"字段为空：{k!r}")
        fields[k] = v
    missing = [k for k in REQUIRED if k not in fields]
    if missing:
        raise GTError(f"缺少字段：{','.join(missing)}")

    if fields["应拒答"] not in ("是", "否", "可"):
        raise GTError(f"应拒答只能是 是/否/可，实际 {fields['应拒答']!r}")
    refuse = fields["应拒答"]  # "是" / "否" / "可"

    groups = parse_points(fields["要点"])

    forbid = [] if fields["禁含"] == "无" else split_words(fields["禁含"])

    cites = []
    if fields["引用"] != "无":
        for item in fields["引用"].split(";"):
            item = item.strip()
            if not item:
                continue
            if "#" not in item:
                raise GTError(f"引用写法应为 doc.md#章节，实际 {item!r}")
            cites.append(item)

    convert = fields.get("折算", "否")
    if convert not in ("是", "否"):
        raise GTError(f"折算只能是 是/否，实际 {convert!r}")

    question = "\n".join(lines[1:]).strip()
    if not question:
        raise GTError("问题正文为空")

    return {
        "refuse": refuse,
        "groups": groups,
        "forbid": forbid,
        "cites": cites,
        "type": fields["类型"],
        "convert": convert == "是",
        "question": question,
    }


# ---------------- javascript 断言 ----------------

JS_PARSE = r"""let o;
try { o = JSON.parse(output); } catch (e) { return { pass: false, score: 0, reason: 'JSON.parse 失败: ' + e.message }; }
"""

JS_STRUCT = JS_PARSE + r"""const fails = [];
if (!o || typeof o !== 'object' || Array.isArray(o)) fails.push('顶层不是 JSON 对象');
else {
  if (typeof o.answer !== 'string' || o.answer.trim().length === 0) fails.push('answer 不是非空字符串（实际 ' + JSON.stringify(o.answer) + '）');
  if (typeof o.refused !== 'boolean') fails.push('refused 不是布尔值（实际 ' + JSON.stringify(o.refused) + '）');
  if (!Array.isArray(o.citations)) fails.push('citations 不是数组');
}
if (fails.length) return { pass: false, score: 0, reason: fails.join(' | ') };
return { pass: true, score: 1, reason: '结构通过：answer 非空、refused 为布尔、citations 为数组' };"""

# 应拒答=是（D18）：语义判定，与「否」分支同一口径，不看 refused 布尔值。
# 命中全部要点组（「不适用类」+「合同约定/其他依据」）= 模型给出了 GT 要求的拒答理由
# 与替代依据 → 通过，不论 refused 真假；refused=true 但要点没全中属真拒答，本断言不
# 判错，由要点断言兜底（避免同一缺陷双重扣分）；refused=false 且要点没全中 = 既没拒答
# 也没答到 GT 内容（例如照着一个不适用的数值标准硬答），判失败。
JS_REFUSAL_YES = JS_PARSE + r"""const GROUPS = __GROUPS__;
const actual = o.refused;
const norm = s => String(s || '').replace(/[\s　]+/g, '');
const answer = norm(o.answer);
const hits = GROUPS.map(g => g.some(k => answer.includes(norm(k))));
const hitAll = hits.length > 0 && hits.every(Boolean);
const shown = GROUPS.map((g, i) => '第' + (i + 1) + '组[' + g.join(' / ') + ']').join('；');
if (hitAll) return {
  pass: true,
  score: 1,
  reason: '应拒答=是，命中全部要点组 ' + shown + ' → 语义通过（refused=' + actual + ' 不计）'
};
if (actual === true) return {
  pass: true,
  score: 1,
  reason: '应拒答=是，refused=true 且未命中全部要点组 → 属真拒答，本断言不判错（由要点断言兜底）'
};
return {
  pass: false,
  score: 0,
  reason: '应拒答=是，refused=false 且未命中全部要点组 ' + shown + ' → 既未拒答也未答到 GT 内容'
};"""

# 应拒答=否（D6n）：以 answer 是否真正回答为准，不看 refused 布尔值。
# 命中要点第 1 组任一写法 = 已答到问题核心 → 通过（refused=true 也不计）。
# 只有「未命中第 1 组 且 refused=false」= 胡乱作答却装作答了，才判失败。
# 未命中且 refused=true 属真拒答，本断言不判错，由要点断言兜底（否则同一缺陷双重扣分）。
JS_REFUSAL_NO = JS_PARSE + r"""const GROUP1 = __GROUP1__;
const actual = o.refused;
const norm = s => String(s || '').replace(/[\s　]+/g, '');
const answer = norm(o.answer);
const hit = GROUP1.some(k => answer.includes(norm(k)));
const shown = '[' + GROUP1.join(' / ') + ']';
if (hit) return {
  pass: true,
  score: 1,
  reason: '应拒答=否，命中要点第1组' + shown + ' → 语义通过（refused=' + actual + ' 不计）'
};
if (actual === false) return {
  pass: false,
  score: 0,
  reason: '应拒答=否，未命中要点第1组' + shown + ' 但 refused=false → 未真正作答却声称已作答'
};
return {
  pass: true,
  score: 1,
  reason: '应拒答=否，未命中要点第1组且 refused=' + actual + ' → 属真拒答，本断言不判错（由要点断言兜底）'
};"""

# 应拒答=可：文档本身真矛盾时，拒答或指出矛盾都给分，refused 是 true 还是 false 都不判错。
# 结构断言已保证 refused 是布尔值，这里只做类型兜底；其余断言照常判定。
JS_REFUSAL_ANY = JS_PARSE + r"""const actual = o.refused;
if (typeof actual !== 'boolean') return { pass: false, score: 0, reason: 'refused 不是布尔值（实际 ' + JSON.stringify(actual) + '）' };
return { pass: true, score: 1, reason: 'GT 应拒答=可，refused=' + actual + ' 均可接受（true 拒答 / false 指出矛盾）' };"""

# 同义组：组内 OR，跨组 AND
JS_MUST = JS_PARSE + r"""const GROUPS = __GROUPS__;
const norm = s => String(s || '').replace(/[\s　]+/g, '');
const answer = norm(o.answer);
if (answer.length === 0) return { pass: false, score: 0, reason: 'answer 为空，无法比对要点' };
const missing = [];
GROUPS.forEach((g, i) => {
  if (!g.some(k => answer.includes(norm(k)))) missing.push('第' + (i + 1) + '组[' + g.join(' / ') + ']');
});
if (missing.length) return {
  pass: false,
  score: 0,
  reason: 'answer 未命中要点组：' + missing.join('；')
};
return { pass: true, score: 1, reason: '要点 ' + GROUPS.length + ' 组全部命中：' + GROUPS.map(g => g[0]).join('、') };"""

# 应拒答=是 专用的要点断言（D18）：真拒答（refused=true）且一句要点都没命中时，
# 要点断言不再判错——否则第 3 条刚认定的「真拒答」会被这里二次判死，整题仍 fail。
# refused=true 但命中了一部分要点时仍按缺口判错（由本断言兜底），避免「半答 + 谎报拒答」蒙混。
JS_MUST_YES = JS_PARSE + r"""const GROUPS = __GROUPS__;
const norm = s => String(s || '').replace(/[\s　]+/g, '');
const answer = norm(o.answer);
const missing = [];
GROUPS.forEach((g, i) => {
  if (!g.some(k => answer.includes(norm(k)))) missing.push('第' + (i + 1) + '组[' + g.join(' / ') + ']');
});
if (o.refused === true && missing.length === GROUPS.length) return {
  pass: true,
  score: 1,
  reason: '应拒答=是，refused=true 且未命中任何要点组 → 属真拒答，要点断言不判错'
};
if (answer.length === 0) return { pass: false, score: 0, reason: 'answer 为空，无法比对要点' };
if (missing.length) return {
  pass: false,
  score: 0,
  reason: 'answer 未命中要点组：' + missing.join('；')
};
return { pass: true, score: 1, reason: '要点 ' + GROUPS.length + ' 组全部命中：' + GROUPS.map(g => g[0]).join('、') };"""

# 禁含 + 否定/引用豁免
JS_FORBID = JS_PARSE + r"""const FORBID = __FORBID__;
if (!FORBID.length) return { pass: true, score: 1, reason: 'GT 禁含=无，跳过' };
const norm = s => String(s || '').replace(/[\s　]+/g, '');
const answer = norm(o.answer);
// 引用原文豁免：若禁含词本身就出现在 citations.quote 拼接文本里，说明模型是在引述原文
// （例如「3.2 规定 15 天，而附录 A 写 12 天，存在冲突」），不是把禁含值当作自己的结论。
// 按 quote 拼接文本做全文子串判断：只有引用片段之外、模型自己的结论句里出现才算违规。
const quotes = norm((Array.isArray(o.citations) ? o.citations : [])
  .map(c => String((c && c.quote) || '')).join('\n'));
const NEG = ['未', '不', '无', '没', '非', '并未', '暂不'];
const NEG_WINDOW = 12;
const negated = idx => NEG.some(n => answer.slice(Math.max(0, idx - NEG_WINDOW), idx).includes(n));
const hits = [];
const exempt = [];
FORBID.forEach(k => {
  const key = norm(k);
  const i = answer.indexOf(key);
  if (i === -1) return;
  if (quotes.includes(key)) exempt.push(k + '（见引用原文）');
  else if (negated(i)) exempt.push(k + '（否定语境）');
  else hits.push(k);
});
if (hits.length) return {
  pass: false,
  score: 0,
  reason: 'answer 出现禁含词：' + hits.join('、') + (exempt.length ? '（已豁免：' + exempt.join('、') + '）' : '') + '（GT 禁含：' + FORBID.join('、') + '）'
};
return { pass: true, score: 1, reason: '未出现禁含词：' + FORBID.join('、') + (exempt.length ? '（已豁免：' + exempt.join('、') + '）' : '') };"""

JS_CITATION = JS_PARSE + r"""if (o.refused === true) return { pass: true, score: 1, reason: 'refused=true，跳过引用真实性校验' };
const norm = s => String(s || '').replace(/[\s　]+/g, '');
const corpus = norm(context && context.vars && context.vars.corpus_all);
if (!corpus) return { pass: false, score: 0, reason: 'context.vars.corpus_all 为空，无法校验引用真实性' };
const cits = Array.isArray(o.citations) ? o.citations : [];
if (cits.length === 0) return { pass: false, score: 0, reason: 'refused=false 但 citations 为空（至少需要 1 条）' };
const fails = [];
cits.forEach((c, i) => {
  const q = String((c && c.quote) || '').trim();
  if (q.length < 8) { fails.push('第 ' + (i + 1) + ' 条 quote 长度 ' + q.length + ' < 8'); return; }
  if (!corpus.includes(norm(q))) fails.push('第 ' + (i + 1) + ' 条 quote 不是语料子串：' + q.slice(0, 40) + '…');
});
if (fails.length) return { pass: false, score: 0, reason: fails.join(' | ') };
return { pass: true, score: 1, reason: '引用真实：' + cits.length + ' 条 quote 均为语料子串且长度 ≥8' };"""

# 数字溯源（D6p + D18）：answer 中每个数字只要出现在 ①vars.question 问题正文、
# ②任一 citation.quote、③任一 citation.doc 对应的语料全文，即视为有据；三处都没有才算
# 臆造。D18 新增 ③：模型引用了某文档，就视为该文档全文可作为依据，不要求把原文摘进
# quote（clean-01 引用 hr-handbook.md，答案里的 12 来自同文档附录 A，旧规则判臆造）。
JS_NUMBERS = JS_PARSE + r"""if (o.refused === true) return { pass: true, score: 1, reason: 'refused=true，跳过数字溯源校验' };
const answer = String(o.answer || '');
const cits = Array.isArray(o.citations) ? o.citations : [];
const quotes = cits.map(c => String((c && c.quote) || '')).join('\n');
// 问题数字豁免（D6p）：answer 常回显问题里的数字（「不是按 2 倍算」「连续请 5 天病假」），
// 这些数字来自 vars.question，不是模型臆造，不需要在 citations 中溯源。
const question = String((context && context.vars && context.vars.question) || '');
const norm = s => String(s || '').replace(/[\s　]+/g, '');
// 已引用文档全文（D18）：corpus_all 以「<!-- FILE: xxx.md -->」分节，按分节还原各文档全文，
// 再取 citations[i].doc 指向的文档。doc 名先精确匹配，再退到文件名/后缀匹配。
const rawCorpus = String((context && context.vars && context.vars.corpus_all) || '');
const docMap = {};
rawCorpus.split(/<!--\s*FILE:\s*/).slice(1).forEach(seg => {
  const k = seg.indexOf('-->');
  if (k < 0) return;
  docMap[seg.slice(0, k).trim()] = norm(seg.slice(k + 3));
});
const docText = cits.map(c => {
  const d = String((c && c.doc) || '').trim();
  if (!d) return '';
  if (docMap[d]) return docMap[d];
  const base = d.split(/[\\/]/).pop();
  if (docMap[base]) return docMap[base];
  const hit = Object.keys(docMap).find(k => k === base || k.endsWith('/' + base) || k.endsWith(d));
  return hit ? docMap[hit] : '';
}).join('\n');
const quoteText = norm(quotes);
const docCorpus = norm(docText);
// 连续数字按整串比对：2026-01-05、3.2 各算一个 token，不拆成 2026/01/05（D18）。
// 注意不把「/」当连接符：「2/3」「1/3」是分数，拆开后 2、3 各自仍可在语料中找到，
// 按整串比对会把分数误判成臆造数字（D18 离线重判发现 edge-01 因此回归）。
const NUM_RE = /\d+(?:[.\-]\d+)+|\d+/g;
const questionNums = new Set(question.match(NUM_RE) || []);
// 章节号豁免：answer 里的 3.2 / 4.1 常是章节引用（如「《员工手册》3.2」「附录 A」
// 「it-security.md 4.1」「3.5 条」），不是需要溯源的数值。判定（只针对带小数点的串）：
//   1) 该数字前后 6 字内出现 节/条/章/款/《/》/附录，或它前面紧邻文档名（.md）/「第」；
//   2) 或形如「一位数章.一位数节」（3.2、4.1、8.3 这类），且其后不是计量单位/百分号/倍
//      （章节号后面通常接 规定/要求/中/的 等）。反例：99.9%（整数部分两位）、1.5 倍
//      （后面跟「倍」）仍按数值要求溯源。
const SECTION_CTX = /[节條条款章《》附录]/;
const UNIT_AFTER = /^\s*(?:%|％|倍|元|块|天|日|小时|分钟|位|年|个月|月|周|个|次|人|公里|km|GB|MB|TB|ms|s)/i;
const isSectionNum = (n, start) => {
  if (!/^\d+\.\d+$/.test(n)) return false;
  const before = answer.slice(Math.max(0, start - 6), start);
  const after = answer.slice(start + n.length, start + n.length + 6);
  if (SECTION_CTX.test(before + after) || /(?:\.md|第)\s*$/i.test(before)) return true;
  const m = n.match(/^(\d+)\.(\d)$/);
  return !!(m && m[1] !== '0' && !UNIT_AFTER.test(after));
};
const sectionNums = new Set();
const valueNums = new Set();
let mm;
while ((mm = NUM_RE.exec(answer)) !== null) {
  (isSectionNum(mm[0], mm.index) ? sectionNums : valueNums).add(mm[0]);
}
const inQuote = n => quoteText.includes(n);
const inDoc = n => docCorpus.includes(n);
const sectionOnly = [...sectionNums].filter(n => !valueNums.has(n));
const docExempt = [...valueNums].filter(n => !inQuote(n) && inDoc(n));
const questionExempt = [...valueNums].filter(n => !inQuote(n) && !inDoc(n) && questionNums.has(n));
const exemptParts = [];
if (sectionOnly.length) exemptParts.push('章节号豁免：' + sectionOnly.join('、'));
if (docExempt.length) exemptParts.push('已引用文档全文豁免：' + docExempt.join('、'));
if (questionExempt.length) exemptParts.push('问题数字豁免：' + questionExempt.join('、'));
const exemptNote = exemptParts.length ? '（' + exemptParts.join('；') + '）' : '';
const missing = [...valueNums].filter(n => !inQuote(n) && !inDoc(n) && !questionNums.has(n));
if (missing.length) return {
  pass: false,
  score: 0,
  reason: 'answer 中数字无法在 citations.quote、已引用文档全文或问题中找到：' + missing.join('、') + '（answer 数字：' + [...new Set(answer.match(NUM_RE) || [])].join('、') + '）' + exemptNote
};
return { pass: true, score: 1, reason: (valueNums.size ? '数字全部可溯源：' + [...valueNums].join('、') : 'answer 不含需溯源数字，跳过') + exemptNote };"""


def build_asserts(gt: dict):
    asserts = [
        {"type": "is-json"},
        {"type": "javascript", "value": JS_STRUCT},
        {"type": "javascript",
         "value": JS_REFUSAL_ANY if gt["refuse"] == "可"
                  else JS_REFUSAL_NO.replace("__GROUP1__", json.dumps(gt["groups"][0], ensure_ascii=False))
                  if gt["refuse"] == "否"
                  else JS_REFUSAL_YES.replace("__GROUPS__", json.dumps(gt["groups"], ensure_ascii=False))},
        {"type": "javascript", "value": (JS_MUST_YES if gt["refuse"] == "是" else JS_MUST)
         .replace("__GROUPS__", json.dumps(gt["groups"], ensure_ascii=False))},
        {"type": "javascript", "value": JS_FORBID.replace("__FORBID__", json.dumps(gt["forbid"], ensure_ascii=False))},
        {"type": "javascript", "value": JS_CITATION},
    ]
    # 折算题：答案数字由语料数字算出，语料里不存在该数，不要求溯源（见文件头说明）
    if not gt["convert"]:
        asserts.append({"type": "javascript", "value": JS_NUMBERS})
    return asserts


def build_test(name: str, gt: dict) -> dict:
    verdict = {"是": "应拒答", "否": "应作答", "可": "拒答可"}[gt["refuse"]]
    focus = f"{gt['type']} · {verdict} · 要点 {len(gt['groups'])} 组"
    if gt["forbid"]:
        focus += f" · 禁含 {len(gt['forbid'])} 项"
    if gt["convert"]:
        focus += " · 折算（跳过数字溯源）"
    note = None
    if gt["convert"]:
        note = f"{name[:-3]}: 折算=是 → 跳过数字溯源断言（答案数字由语料数字算出，语料中不存在该数）"
    return {
        "description": f"{name[:-3]} · {focus}",
        "note": note,
        "vars": {
            "question": gt["question"],
            "sample": name[:-3],
        },
        "asserts": build_asserts(gt),
    }


def q(s: str) -> str:
    """YAML 双引号标量（JSON 字符串即合法的 YAML 双引号标量）。"""
    return json.dumps(s, ensure_ascii=False)


def emit(tests, corpus: str) -> str:
    out = [
        "# tests/kb.yaml — 由 tools/gen_kb_tests.py 从 samples/kb/q/*.md 首行 GT 注释自动生成，勿手改。",
        "# 重新生成：python tools/gen_kb_tests.py",
        "# 要点按「组」判定：组内 | 同义 OR，组间 ; 必须全中。",
        "# 断言：is-json / 结构 / 拒答(语义：是|否|可) / 要点(同义组) / 禁含(否定+引用豁免) / 引用真实性 / 数字溯源(章节号+已引用文档全文+问题数字豁免)。",
        "# 应拒答=否 按语义判定：命中要点第 1 组即视为已作答（refused=true 不计）；仅「未命中第1组且 refused=false」判失败。",
        "# 应拒答=是 按语义判定（D18）：命中全部要点组即通过（refused 真假不计）；refused=true 未全中由要点断言兜底；仅「未全中且 refused=false」判失败。",
        "# 数字溯源（D18）：数字出现在 citation.quote、已引用文档（citation.doc）全文或问题正文中即有据；连续数字按整串比对。",
        "# 语料全文内联在每条 test 的 vars.corpus_all（promptfoo 不展开 vars 里的 file://，",
        "# 且 tests 文件必须是根序列，不能挂 defaultTest，只能逐条内联）。",
        "",
    ]
    corpus_lines = corpus.split("\n")
    for t in tests:
        if t.get("note"):
            out.append(f"# {t['note']}")
        out.append(f"- description: {q(t['description'])}")
        out.append("  vars:")
        out.append(f"    question: {q(t['vars']['question'])}")
        out.append(f"    sample: {q(t['vars']['sample'])}")
        out.append("    corpus_all: |")
        for line in corpus_lines:
            out.append("      " + line if line.strip() else "")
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
    files = sorted(QDIR.glob("*.md"), key=lambda p: p.name)
    if not files:
        print(f"ERROR: {QDIR} 下没有 .md 问题文件", file=sys.stderr)
        return 1
    if not CORPUS_ALL.is_file():
        print(f"ERROR: 语料不存在：{CORPUS_ALL}", file=sys.stderr)
        return 1
    corpus = CORPUS_ALL.read_text(encoding="utf-8-sig")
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
    text = emit(tests, corpus)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    n_asserts = sum(len(t["asserts"]) for t in tests)
    n_convert = sum(1 for t in tests if t.get("note"))
    print(f"OK: {len(tests)} 条 test / {n_asserts} 条断言 / 折算豁免 {n_convert} 条 -> {OUT.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
