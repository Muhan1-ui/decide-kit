"""D6e 路线 B（kb-rag）：本地 BM25 检索 top-5 段落后再作答。

检索完全用标准库实现（字符 2-gram + BM25，k1=1.5，b=0.75），不安装任何包：
- 4 份语料按文件名顺序读取（不读 _all.md）；
- 按 `## ` / `### ` 标题切段，段文本保留标题行；
- 对问题做同样的 2-gram 切分后打分，取 top-5 段落拼进提示词的 <<<CONTEXT>>> 占位处。

检索函数可在模块级单独调用，不触发任何模型请求：
    python -c "from routes.kb_b import retrieve; ..."
    python routes/kb_b.py --retrieve "满 3 年年假多少天"

模型请求复用 routes/kb_a.py 的 chat()（同一网关、同一参数、同样重试 1 次）。
"""
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kb_a import chat, _read_input  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CORPUS_DIR = ROOT / "samples" / "kb" / "corpus"
DOC_ORDER = ("expense-policy.md", "hr-handbook.md", "it-security.md", "product-faq.md")

HEAD_RE = re.compile(r"^(#{2,3})\s+(.*)$")
NUM_SEC_RE = re.compile(r"^(\d+(?:\.\d+)*)")
APPENDIX_SEC_RE = re.compile(r"^(附录)\s*([A-Za-z0-9]+)")
WS_RE = re.compile(r"[\s　]+")

K1 = 1.5
B = 0.75


class RetrievalError(Exception):
    pass


def _norm(s: str) -> str:
    return WS_RE.sub("", str(s)).lower()


def _bigrams(s: str):
    return [s[i:i + 2] for i in range(len(s) - 1)]


def _section_of(title: str) -> str:
    m = NUM_SEC_RE.match(title)
    if m:
        return m.group(1)
    m = APPENDIX_SEC_RE.match(title)
    if m:
        return m.group(1) + m.group(2)
    parts = title.split()
    return parts[0] if parts else "文档头"


def load_chunks():
    """按文件名顺序把 4 份语料切成段落列表。返回 [{doc, section, heading, text}]。"""
    chunks = []
    for name in DOC_ORDER:
        path = CORPUS_DIR / name
        if not path.exists():
            raise RetrievalError(f"缺少语料文件：{path}")
        text = path.read_text(encoding="utf-8")
        preamble = []
        cur = None
        start = len(chunks)

        def flush():
            nonlocal cur
            if cur is None:
                return
            body = "\n".join(cur["lines"]).strip()
            if body:
                chunks.append({
                    "doc": name,
                    "section": cur["section"],
                    "heading": cur["heading"].strip(),
                    "text": cur["heading"].strip() + "\n" + body,
                })
            cur = None

        for line in text.splitlines():
            m = HEAD_RE.match(line)
            if m:
                flush()
                title = m.group(2).strip()
                cur = {"heading": line, "section": _section_of(title), "lines": []}
            elif cur is None:
                if line.strip():
                    preamble.append(line)
            else:
                cur["lines"].append(line)
        flush()

        if preamble:
            title = preamble[0].lstrip("#").strip()
            chunks.insert(start, {
                "doc": name,
                "section": "文档头",
                "heading": preamble[0].strip(),
                "text": "\n".join(preamble).strip(),
            })
            _ = title
    return chunks


_CACHE = {"chunks": None, "tf": None, "df": None, "avgdl": 0.0}


def _index():
    if _CACHE["chunks"] is None:
        chunks = load_chunks()
        tfs = []
        df = Counter()
        for c in chunks:
            tf = Counter(_bigrams(_norm(c["text"])))
            tfs.append(tf)
            for term in tf:
                df[term] += 1
        _CACHE.update({
            "chunks": chunks,
            "tf": tfs,
            "df": df,
            "avgdl": (sum(sum(tf.values()) for tf in tfs) / len(tfs)) if tfs else 0.0,
        })
    return _CACHE


def retrieve(question: str, topk: int = 5):
    """返回按 BM25 分数降序的前 topk 段：list[{doc, section, heading, text, score}]。"""
    idx = _index()
    chunks, tfs, df, avgdl = idx["chunks"], idx["tf"], idx["df"], idx["avgdl"]
    q_terms = _bigrams(_norm(question))
    if not q_terms or not chunks:
        return []

    n = len(chunks)
    idf = {}
    for term in set(q_terms):
        d = df.get(term, 0)
        idf[term] = math.log(1.0 + (n - d + 0.5) / (d + 0.5))

    scored = []
    for i, tf in enumerate(tfs):
        dl = sum(tf.values())
        score = 0.0
        for term in q_terms:
            f = tf.get(term, 0)
            if not f:
                continue
            score += idf[term] * (f * (K1 + 1)) / (f + K1 * (1 - B + B * dl / avgdl))
        scored.append((score, i))

    scored.sort(key=lambda x: (-x[0], x[1]))
    out = []
    for score, i in scored[:topk]:
        c = chunks[i]
        out.append({
            "doc": c["doc"],
            "section": c["section"],
            "heading": c["heading"],
            "text": c["text"],
            "score": round(score, 4),
        })
    return out


def build_context(chunks) -> str:
    return "\n\n".join(
        f"<!-- 来源: {c['doc']} · {c['section']} -->\n{c['text']}" for c in chunks
    )


def build_prompt(prompt: str, question: str) -> str:
    ctx = build_context(retrieve(question, topk=5))
    if "<<<CONTEXT>>>" in prompt:
        return prompt.replace("<<<CONTEXT>>>", ctx)
    return ctx + "\n\n" + prompt


def run(prompt: str, vars_: dict) -> str:
    question = str(vars_.get("question") or "").strip()
    return chat(build_prompt(prompt, question))


def call_api(prompt, options=None, context=None):
    vars_ = (context or {}).get("vars", {}) or {}
    try:
        return {"output": run(prompt, vars_)}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) >= 2 and sys.argv[1] == "--retrieve":
        qtext = " ".join(sys.argv[2:]).strip()
        for rank, c in enumerate(retrieve(qtext, topk=5), 1):
            print(f"[{rank}] {c['doc']}#{c['section']} score={c['score']}")
            print(c["text"][:80].replace("\n", " / "))
        sys.exit(0)
    p, v = _read_input()
    try:
        sys.stdout.write(run(p, v))
    except Exception as e:  # noqa: BLE001
        sys.stdout.write("PROVIDER_ERROR: " + str(e))
