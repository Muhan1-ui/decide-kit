"""D10b 路线 B（resume-rubric，两段式）：先拆 JD 清单，再逐项打分。

第一段：把 JD 拆成结构化清单 {"hard":[],"plus":[],"reject_rules":[]}。
        对外暴露 parse_jd(jd_text) -> dict 便于单独验证：
            python -c "import sys; sys.path.insert(0,'routes'); from resume_b import parse_jd; ..."
第二段：把 JD 清单 + 简历给模型，逐项判定后输出打分卡 JSON，
        再由 to_contract() 映射成与路线 A 一致的五字段契约。

注意：第一段对 21 条简历是同一份 JD 输入，结果本可缓存；这里按要求每条照常调用一次，
不做缓存优化。

prompts/resume_b.txt 以 ===STAGE1=== / ===STAGE2=== 分成两段模板。
模型请求复用 routes/resume_a.py 的 chat()（同一网关、同一参数、同样重试 1 次）。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from resume_a import chat, read_var, _read_input  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PROMPT_PATH = ROOT / "prompts" / "resume_b.txt"
JD_PATH = ROOT / "samples" / "resume" / "jd.md"

S1 = "===STAGE1==="
S2 = "===STAGE2==="
JD_PH = "{{jd}}"
CHECKLIST_PH = "{{jd_checklist}}"
RESUME_PH = "{{resume}}"

LIST_KEYS = ("hard", "plus", "reject_rules")
DECISION_ALIASES = {
    "进面": "进面",
    "是": "进面",
    "通过": "进面",
    "不进面": "不进面",
    "否": "不进面",
    "不通过": "不进面",
    "淘汰": "不进面",
}


def _strip_fence(s: str) -> str:
    s = s.strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        s = "\n".join(lines).strip()
    return s


def load_templates():
    with open(PROMPT_PATH, encoding="utf-8") as f:
        text = f.read()
    if S1 not in text or S2 not in text:
        raise RuntimeError(f"{PROMPT_PATH} 缺少 {S1} 或 {S2} 分段标记")
    stage1, stage2 = text.split(S1, 1)[1].split(S2, 1)
    return stage1.strip(), stage2.strip()


def parse_jd(jd_text: str) -> dict:
    """第一段：JD -> {"hard":[...], "plus":[...], "reject_rules":[...]}。解析失败抛 RuntimeError。"""
    stage1, _ = load_templates()
    raw = chat(stage1.replace(JD_PH, jd_text))
    txt = _strip_fence(raw)
    try:
        obj = json.loads(txt)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"JD 清单不是合法 JSON：{e}; 原文前 200 字：{raw[:200]!r}")
    if not isinstance(obj, dict):
        raise RuntimeError(f"JD 清单顶层应为对象，实际 {type(obj).__name__}")
    out = {}
    for k in LIST_KEYS:
        v = obj.get(k)
        if not isinstance(v, list):
            raise RuntimeError(f"JD 清单字段 {k!r} 应为数组，实际 {type(v).__name__}")
        out[k] = [str(x).strip() for x in v if str(x).strip()]
    return out


def get_jd(prompt: str, vars_: dict) -> str:
    text = read_var(vars_, "jd")
    if text.strip():
        return text
    try:
        return JD_PATH.read_text(encoding="utf-8-sig")
    except OSError:
        return ""


def get_resume(prompt: str, vars_: dict) -> str:
    """拿不到 vars 时，从已渲染的 prompt 的 STAGE2 段兜底（尽量取正文）。"""
    text = read_var(vars_, "resume")
    if text.strip():
        return text
    if S2 in prompt:
        return prompt.split(S2, 1)[1].strip()
    return prompt


def parse_rubric(raw: str) -> dict:
    txt = _strip_fence(raw)
    try:
        obj = json.loads(txt)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"打分卡不是合法 JSON：{e}; 原文前 200 字：{raw[:200]!r}")
    if not isinstance(obj, dict):
        raise RuntimeError(f"打分卡顶层应为对象，实际 {type(obj).__name__}")
    for k in ("hard_items", "plus_items"):
        v = obj.get(k)
        if not isinstance(v, list):
            raise RuntimeError(f"打分卡字段 {k!r} 应为数组，实际 {type(v).__name__}")
    for k in ("reject_hits", "risks"):
        v = obj.get(k)
        if v is None:
            obj[k] = []
        elif not isinstance(v, list):
            raise RuntimeError(f"打分卡字段 {k!r} 应为数组，实际 {type(v).__name__}")
    return obj


def to_contract(rubric: dict) -> dict:
    """打分卡 -> 统一契约 {decision, score, hits, rejects, risks, reason}。"""
    hits = []
    for key in ("hard_items", "plus_items"):
        for x in rubric.get(key, []):
            if isinstance(x, dict) and x.get("met") is True:
                item = str(x.get("item", "")).strip()
                if item:
                    hits.append(item)
    # 去重且保序
    seen = set()
    hits = [h for h in hits if not (h in seen or seen.add(h))]

    rejects = [str(x).strip() for x in (rubric.get("reject_hits") or []) if str(x).strip()]
    risks = [str(x).strip() for x in (rubric.get("risks") or []) if str(x).strip()]

    decision = str(rubric.get("decision", "")).strip()
    decision = DECISION_ALIASES.get(decision, decision)

    score = rubric.get("score")
    if isinstance(score, bool):
        score = None
    elif isinstance(score, float) and score.is_integer():
        score = int(score)

    reason = str(rubric.get("reason", "")).strip()
    return {
        "decision": decision,
        "score": score,
        "hits": hits,
        "rejects": rejects,
        "risks": risks,
        "reason": reason,
    }


def run(prompt: str, vars_: dict) -> str:
    jd = get_jd(prompt, vars_)
    checklist = parse_jd(jd)  # 每条简历都调用一次（按要求不做缓存）
    resume = get_resume(prompt, vars_)
    _, stage2 = load_templates()
    raw = chat(
        stage2.replace(CHECKLIST_PH, json.dumps(checklist, ensure_ascii=False, indent=2)).replace(
            RESUME_PH, resume
        )
    )
    return json.dumps(to_contract(parse_rubric(raw)), ensure_ascii=False)


def call_api(prompt, options=None, context=None):
    vars_ = (context or {}).get("vars", {}) or {}
    try:
        return {"output": run(prompt, vars_)}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    p, v = _read_input()
    try:
        sys.stdout.write(run(p, v))
    except Exception as e:  # noqa: BLE001
        sys.stdout.write("PROVIDER_ERROR: " + str(e))
