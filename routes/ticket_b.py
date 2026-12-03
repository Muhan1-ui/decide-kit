"""D7b 路线 B（ticket-knn）：纯本地 BM25 kNN，全程不调用任何模型。

- 训练集：samples/ticket/train/ 40 条，首行 GT 注释取「类别」，其余为工单正文。
- 相似度：字符 2-gram + BM25（k1=1.5，b=0.75），对每条工单给 40 条训练样本打分。
- 取 top-5 近邻按分数加权投票得 category；confidence = top1 分数 / top5 分数之和。
- reason 列出近邻及分数；evidence 取工单与 top1 近邻的最长公共片段（不足 6 字退化为前 30 字）。
- 次要诉求：top-5 投票里第二个类别若达到最高票的一定比例（SECONDARY_RATIO），写进 secondary。

只用标准库（json / math / re / sys / pathlib / collections），没有任何 HTTP 或网关调用。
可单独调用：from routes.ticket_b import classify; classify("工单全文")
命令行：python routes/ticket_b.py --classify samples/ticket/test/clean-01.md
"""
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRAIN_DIR = ROOT / "samples" / "ticket" / "train"

CATEGORIES = ("退款退货", "物流延迟", "商品质量", "账号问题", "发票开票", "投诉建议", "其他咨询")
K1 = 1.5
B = 0.75
TOPK = 5
SECONDARY_RATIO = 0.5
EVIDENCE_MIN = 6
EVIDENCE_FALLBACK = 30

FIRST_LINE_RE = re.compile(r"^<!--\s*GT:\s*(.*?)\s*-->\s*$")
WS_RE = re.compile(r"[\s　]+")
GT_COMMENT_RE = re.compile(r"^\s*<!--.*?-->\s*", re.DOTALL)


class CorpusError(Exception):
    pass


def _norm(s: str) -> str:
    return WS_RE.sub("", str(s)).lower()


def _bigrams(s: str):
    s = _norm(s)
    return [s[i:i + 2] for i in range(len(s) - 1)]


def _squash(s: str) -> str:
    return WS_RE.sub(" ", str(s)).strip()


def _strip_gt(text: str) -> str:
    """去掉开头的 GT 注释行（调用方直接传整个 .md 文件时也安全）。"""
    return GT_COMMENT_RE.sub("", str(text), count=1).strip()


def _category_of(first_line: str) -> str:
    m = FIRST_LINE_RE.match(first_line.strip())
    if not m:
        raise CorpusError(f"首行不是 GT 注释：{first_line[:80]!r}")
    for part in m.group(1).split("|"):
        k, _, v = part.strip().partition("=")
        if k.strip() == "类别":
            cat = v.strip()
            if cat not in CATEGORIES:
                raise CorpusError(f"类别不在七类名单内：{cat!r}")
            return cat
    raise CorpusError("GT 缺少「类别」字段")


_CORPUS = None


def load_corpus():
    """读取 40 条训练样本，计算 tf / 文档长度 / idf；结果缓存。"""
    global _CORPUS
    if _CORPUS is not None:
        return _CORPUS
    docs = []
    for p in sorted(TRAIN_DIR.glob("train-*.md"), key=lambda x: x.name):
        raw = p.read_text(encoding="utf-8-sig")
        lines = raw.splitlines()
        if not lines:
            raise CorpusError(f"{p.name}: 文件为空")
        category = _category_of(lines[0])
        body = "\n".join(lines[1:]).strip()
        grams = _bigrams(body)
        docs.append({
            "id": p.stem,
            "category": category,
            "text": body,
            "flat": _squash(body),
            "tf": Counter(grams),
            "dl": len(grams),
        })
    if len(docs) != 40:
        raise CorpusError(f"{TRAIN_DIR} 下应为 40 条 train-*.md，实际 {len(docs)} 条")
    n = len(docs)
    avgdl = sum(d["dl"] for d in docs) / n
    df = Counter()
    for d in docs:
        df.update(d["tf"].keys())
    idf = {g: math.log(1 + (n - c + 0.5) / (c + 0.5)) for g, c in df.items()}
    _CORPUS = {"docs": docs, "idf": idf, "avgdl": avgdl}
    return _CORPUS


def _bm25(query_grams, doc, idf, avgdl) -> float:
    score = 0.0
    dl = doc["dl"]
    norm = K1 * (1 - B + B * dl / avgdl) if avgdl else K1
    for g in set(query_grams):
        tf = doc["tf"].get(g)
        if not tf:
            continue
        score += idf.get(g, 0.0) * tf * (K1 + 1) / (tf + norm)
    return score


def _longest_common_substring(a: str, b: str) -> str:
    """最长公共子串（DP 只保留两行）；a、b 均为已压平空白的小写文本。"""
    a = a.lower()
    b = b.lower()
    if not a or not b:
        return ""
    prev = [0] * (len(b) + 1)
    best = end = 0
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        ai = a[i - 1]
        for j in range(1, len(b) + 1):
            if ai == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best, end = cur[j], i
        prev = cur
    return a[end - best:end] if best else ""


def classify(text: str) -> dict:
    """对一张工单做 BM25 kNN 分类，返回输出契约要求的 dict。不调用任何模型。"""
    corpus = load_corpus()
    docs, idf, avgdl = corpus["docs"], corpus["idf"], corpus["avgdl"]
    ticket = _strip_gt(text)
    flat_ticket = _squash(ticket)
    query_grams = _bigrams(ticket)

    scored = [(_bm25(query_grams, d, idf, avgdl), d) for d in docs]
    scored.sort(key=lambda x: (-x[0], x[1]["id"]))

    top = scored[:TOPK]
    total = sum(s for s, _ in top)
    confidence = (top[0][0] / total) if total > 0 else 0.0

    votes = defaultdict(float)
    for s, d in top:
        if s > 0:
            votes[d["category"]] += s
    if votes:
        ranked = sorted(votes.items(), key=lambda kv: (-kv[1], CATEGORIES.index(kv[0])))
        category, top_vote = ranked[0]
        secondary = "无"
        if len(ranked) > 1 and top_vote > 0 and ranked[1][1] >= SECONDARY_RATIO * top_vote:
            secondary = ranked[1][0]
    else:
        category, secondary = "其他咨询", "无"

    reason = "近邻：" + ", ".join(f"{d['id']}({s:.1f})" for s, d in top)
    neighbor_flat = top[0][1]["flat"] if top else ""
    evidence = _longest_common_substring(flat_ticket, neighbor_flat)
    if len(evidence) < EVIDENCE_MIN:
        evidence = flat_ticket[:EVIDENCE_FALLBACK]

    return {
        "category": category,
        "confidence": round(min(max(confidence, 0.0), 1.0), 4),
        "secondary": secondary,
        "reason": reason,
        "evidence": evidence,
    }


def read_ticket_var(vars_) -> str:
    t = vars_.get("ticket") if isinstance(vars_, dict) else None
    if not isinstance(t, str):
        return ""
    if t.startswith("file://"):
        p = Path(t[len("file://"):])
        if not p.is_absolute():
            p = ROOT / p
        try:
            return p.read_text(encoding="utf-8-sig")
        except OSError:
            return ""
    return t


def run(prompt: str, vars_) -> str:
    ticket = read_ticket_var(vars_) or prompt
    return json.dumps(classify(ticket), ensure_ascii=False)


def call_api(prompt, options=None, context=None):
    vars_ = (context or {}).get("vars", {}) or {}
    try:
        return {"output": run(prompt, vars_)}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


def _read_input():
    if len(sys.argv) >= 2:
        prompt = sys.argv[1]
        ctx = {}
        if len(sys.argv) >= 4:
            try:
                ctx = json.loads(sys.argv[3])
            except Exception:  # noqa: BLE001
                ctx = {}
        return prompt, (ctx.get("vars") or {})
    raw = sys.stdin.buffer.read().decode("utf-8")
    obj = json.loads(raw)
    return obj.get("prompt", ""), (obj.get("vars") or {})


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) >= 2 and sys.argv[1] == "--classify":
        arg = " ".join(sys.argv[2:]).strip()
        if not arg:
            print("用法：python routes/ticket_b.py --classify <工单文本或 .md 路径>", file=sys.stderr)
            sys.exit(2)
        p = Path(arg)
        content = p.read_text(encoding="utf-8-sig") if p.is_file() else arg
        print(json.dumps(classify(content), ensure_ascii=False, indent=2))
        sys.exit(0)
    p, v = _read_input()
    try:
        sys.stdout.write(run(p, v))
    except Exception as e:  # noqa: BLE001
        sys.stdout.write("PROVIDER_ERROR: " + str(e))
