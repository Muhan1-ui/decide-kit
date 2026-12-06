"""D13b 路线 B（会议纪要，两段式）：自写 provider，请求姿势与 routes/meeting_a.py 一致。

第一段：会议转写 -> 事实卡片 {"utterances":[{speaker,verbatim,type,what}],"attendees":[]}，
        对外暴露 extract_facts(transcript) -> dict 便于单独验证：
            python -c "import sys; sys.path.insert(0,'routes'); from meeting_b import extract_facts; ..."
第二段：事实卡片 -> 与路线 A 相同的最终 JSON 契约（meeting_type/attendees/action_items/
        decisions/non_actions）。

prompts/meeting_b.txt 以 ===STAGE1=== / ===STAGE2=== 分成两段模板。
转写取自 vars.transcript（file:// 自行读文件；若拿不到，从渲染后的 prompt 中
“会议记录全文如下：”之后截取）。

兼容两种 promptfoo 接入方式：
- exec provider：promptfoo 以 `python routes/meeting_b.py <prompt> <options_json> <context_json>` 调用，
  stdout 即输出。若无 argv，则从 stdin 读 JSON 对象（含 prompt / vars）。
- python provider：promptfoo 调用 call_api(prompt, options, context)，返回 {"output": ...}。
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from meeting_a import _read_input  # noqa: E402

BASE_URL = os.environ.get("DECIDEKIT_GATEWAY_URL", "http://127.0.0.1:3425/v1/chat/completions")
API_KEY = os.environ.get("DECIDEKIT_GATEWAY_KEY", "magpie")
MODEL = "workbuddy/deepseek-v4.1-flash"
TIMEOUT = 180

HERE = os.path.dirname(os.path.abspath(__file__))
PROMPT_PATH = os.path.join(HERE, "..", "prompts", "meeting_b.txt")
S1 = "===STAGE1==="
S2 = "===STAGE2==="
TRANSCRIPT_PH = "{{transcript}}"
FACTS_PH = "{{facts}}"
MARKER = "会议记录全文如下："
VALID_TYPES = {"commit", "reject", "undecided", "info"}


def _log_llm(model: str, payload: dict, content: str) -> None:
    """D37 旁路日志：记录 finish_reason / usage；任何异常都吞掉，不影响请求本身。"""
    try:
        usage = payload.get("usage") or {}
        details = usage.get("completion_tokens_details") or {}
        choice = (payload.get("choices") or [{}])[0] or {}
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "route": "meeting_b",
            "model": model,
            "finish_reason": choice.get("finish_reason"),
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "reasoning_tokens": details.get("reasoning_tokens"),
            "content_chars": len(content),
        }
        base = os.environ.get("LOCALAPPDATA")
        if not base:
            return
        path = Path(base) / "Temp" / "decide-kit-llm.jsonl"
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass


def chat(content: str) -> str:
    """与 routes/meeting_a.py 的 chat() 同一请求姿势（D14 起两边口径统一）。

    2026-11-28 实测：网关对嵌套 reasoning={"effort":"none"} 不生效，reasoning_tokens
    仍有 3.6k-7.8k，会吃掉 max_tokens=8000 造成长输出截断（finish_reason=length）；
    只有顶层 reasoning_effort="none" 能让 reasoning_tokens 归零。D14 起所有 provider
    统一使用顶层字段，本文件不再保留嵌套写法。
    """
    body = {
        "model": MODEL,
        "messages": [{"role": "user", "content": content}],
        "max_tokens": 8000,
        "temperature": 0,
        "reasoning_effort": "none",
    }
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    last_err = None
    for attempt in range(2):
        req = urllib.request.Request(
            BASE_URL,
            data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + API_KEY,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            content = payload["choices"][0]["message"]["content"] or ""
            _log_llm(body["model"], payload, content)
            return content
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:500]
            last_err = f"HTTPError {e.code}: {detail}"
        except Exception as e:  # noqa: BLE001
            last_err = f"{type(e).__name__}: {e}"
        if attempt == 0:
            time.sleep(2)
    raise RuntimeError(last_err)


def load_templates():
    with open(PROMPT_PATH, encoding="utf-8") as f:
        text = f.read()
    if S1 not in text or S2 not in text:
        raise RuntimeError(f"{PROMPT_PATH} 缺少 {S1} 或 {S2} 分段标记")
    stage1, stage2 = text.split(S1, 1)[1].split(S2, 1)
    return stage1.strip(), stage2.strip()


def get_transcript(prompt: str, vars_: dict) -> str:
    t = vars_.get("transcript") if isinstance(vars_, dict) else None
    if isinstance(t, str) and t.strip():
        if t.startswith("file://"):
            with open(t[len("file://"):], encoding="utf-8") as f:
                return f.read()
        return t
    if MARKER in prompt:
        return prompt.split(MARKER, 1)[1].split(S2, 1)[0].strip()
    return prompt


def _strip_fence(s: str) -> str:
    s = s.strip()
    m = re.fullmatch(r"```(?:json)?\s*(.*?)```", s, flags=re.S)
    return m.group(1).strip() if m else s


def _normalize(obj) -> dict:
    if not isinstance(obj, dict):
        raise RuntimeError(f"事实卡片顶层应为对象，实际 {type(obj).__name__}")
    utts = obj.get("utterances")
    if not isinstance(utts, list):
        raise RuntimeError(f"utterances 应为数组，实际 {type(utts).__name__}")
    cleaned = []
    for x in utts:
        if not isinstance(x, dict):
            continue
        typ = str(x.get("type", "")).strip().lower()
        if typ not in VALID_TYPES:
            raise RuntimeError(f"事实 type 非法：{typ!r}（应为 commit/reject/undecided/info）")
        verbatim = str(x.get("verbatim", "")).strip()
        if not verbatim:
            raise RuntimeError("事实 verbatim 为空")
        cleaned.append({
            "speaker": str(x.get("speaker", "")).strip() or "未知",
            "verbatim": verbatim,
            "type": typ,
            "what": str(x.get("what", "")).strip(),
        })
    attendees = obj.get("attendees")
    if not isinstance(attendees, list):
        attendees = []
    attendees = [str(a).strip() for a in attendees if str(a).strip()]
    return {"utterances": cleaned, "attendees": attendees}


def extract_facts(transcript: str) -> dict:
    """第一段：从会议转写抽取事实卡片。非法 JSON / 非法 type 重试一次，仍失败抛 RuntimeError。"""
    stage1, _ = load_templates()
    prompt = stage1.replace(TRANSCRIPT_PH, transcript)
    last = None
    for _ in range(2):
        raw = chat(prompt)
        try:
            return _normalize(json.loads(_strip_fence(raw)))
        except Exception as e:  # noqa: BLE001
            last = f"{e}; 原文前 200 字：{raw[:200]!r}"
    raise RuntimeError("事实卡片解析失败：" + str(last))


def run(prompt: str, vars_: dict) -> str:
    transcript = get_transcript(prompt, vars_)
    facts = extract_facts(transcript)
    _, stage2 = load_templates()
    return chat(stage2.replace(FACTS_PH, json.dumps(facts, ensure_ascii=False, indent=1)))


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
