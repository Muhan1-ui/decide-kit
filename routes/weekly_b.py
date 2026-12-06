"""D9b 路线 B（周报生成，两段式）：自写 provider，请求姿势与 routes/contract_a.py 一致。

第一段：把材料渲染进 prompts/weekly_b.txt 的 STAGE1，抽出事实清单 JSON 数组
        [{source, fact, status}]；对外暴露 build_facts(material) -> list 便于单独验证。
第二段：把事实清单渲染进 STAGE2，组织成六键周报契约。

prompts/weekly_b.txt 以 ===STAGE1=== / ===STAGE2=== 分成两段模板。
材料取自 vars.material（file:// 自行读文件；若拿不到，从渲染后的 prompt 中 STAGE1 之后截取）。

兼容两种 promptfoo 接入方式：
- exec provider：promptfoo 以 `python routes/weekly_b.py <prompt> <options_json> <context_json>` 调用，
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

BASE_URL = os.environ.get("DECIDEKIT_GATEWAY_URL", "http://127.0.0.1:3425/v1/chat/completions")
API_KEY = os.environ.get("DECIDEKIT_GATEWAY_KEY", "magpie")
MODEL = "workbuddy/deepseek-v4.1-flash"
TIMEOUT = 180

HERE = os.path.dirname(os.path.abspath(__file__))
PROMPT_PATH = os.path.join(HERE, "..", "prompts", "weekly_b.txt")
S1 = "===STAGE1==="
S2 = "===STAGE2==="
MATERIAL_PLACEHOLDER = "{{material}}"
FACTS_PLACEHOLDER = "{{facts}}"
VALID_STATUS = {"done", "doing", "risk", "plan"}


def _log_llm(model: str, payload: dict, content: str) -> None:
    """D37 旁路日志：记录 finish_reason / usage；任何异常都吞掉，不影响请求本身。"""
    try:
        usage = payload.get("usage") or {}
        details = usage.get("completion_tokens_details") or {}
        choice = (payload.get("choices") or [{}])[0] or {}
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "route": "weekly_b",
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
    """发一次 user 消息，返回 content 字符串；超时/网络/HTTP 错误重试 1 次。"""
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
    after1 = text.split(S1, 1)[1]
    stage1, stage2 = after1.split(S2, 1)
    return stage1.strip(), stage2.strip()


def get_material(prompt: str, vars_: dict) -> str:
    m = vars_.get("material") if isinstance(vars_, dict) else None
    if isinstance(m, str) and m.strip():
        if m.startswith("file://"):
            with open(m[len("file://"):], encoding="utf-8") as f:
                return f.read()
        return m
    if S1 in prompt:
        return prompt.split(S1, 1)[1].split(S2, 1)[0].strip()
    return prompt


def _strip_fence(s: str) -> str:
    s = s.strip()
    m = re.fullmatch(r"```(?:json)?\s*(.*?)```", s, flags=re.S)
    return m.group(1).strip() if m else s


def build_facts(material: str) -> list:
    """第一段：从材料抽取事实清单，返回 [{source, fact, status}]。解析失败抛 RuntimeError。"""
    stage1, _ = load_templates()
    raw = chat(stage1.replace(MATERIAL_PLACEHOLDER, material))
    txt = _strip_fence(raw)
    try:
        facts = json.loads(txt)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"事实清单不是合法 JSON：{e}; 原文前 200 字：{raw[:200]!r}")
    if not isinstance(facts, list):
        raise RuntimeError(f"事实清单顶层应为数组，实际 {type(facts).__name__}")
    cleaned = []
    for x in facts:
        if not isinstance(x, dict):
            continue
        cleaned.append({
            "source": str(x.get("source", "")).strip(),
            "fact": str(x.get("fact", "")).strip(),
            "status": str(x.get("status", "")).strip().lower(),
        })
    for x in cleaned:
        if x["status"] not in VALID_STATUS:
            raise RuntimeError(f"事实 status 非法：{x['status']!r}（应为 done/doing/risk/plan）")
    return cleaned


def run(prompt: str, vars_: dict) -> str:
    material = get_material(prompt, vars_)
    facts = build_facts(material)
    _, stage2 = load_templates()
    return chat(stage2.replace(FACTS_PLACEHOLDER, json.dumps(facts, ensure_ascii=False, indent=2)))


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
    p, v = _read_input()
    try:
        sys.stdout.write(run(p, v))
    except Exception as e:  # noqa: BLE001
        sys.stdout.write("PROVIDER_ERROR: " + str(e))
