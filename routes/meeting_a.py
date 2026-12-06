"""D4b 路线 A（会议纪要）：单段式自写 provider，结构照抄 routes/contract_a.py。

会议记录全文取自 vars.transcript（promptfoo 已把 file:// 解析成文本；若仍是 file:// 则自行读文件）；
若拿不到，则从渲染后的 prompt 中提示词末尾标记“会议记录全文如下：”之后截取。
取到全文后用 prompts/meeting_a.txt 渲染出最终提示词发给网关。

兼容两种 promptfoo 接入方式：
- exec provider：promptfoo 以 `python routes/meeting_a.py <prompt> <options_json> <context_json>` 调用，
  stdout 即输出。若无 argv，则从 stdin 读 JSON 对象（含 prompt / vars）。
- python provider：promptfoo 调用 call_api(prompt, options, context)，返回 {"output": ...}。
"""
import json
import os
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
PROMPT_PATH = os.path.join(HERE, "..", "prompts", "meeting_a.txt")
MARKER = "会议记录全文如下："
PLACEHOLDER = "{{transcript}}"


def _log_llm(model: str, payload: dict, content: str) -> None:
    """D37 旁路日志：记录 finish_reason / usage；任何异常都吞掉，不影响请求本身。"""
    try:
        usage = payload.get("usage") or {}
        details = usage.get("completion_tokens_details") or {}
        choice = (payload.get("choices") or [{}])[0] or {}
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "route": "meeting_a",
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


def get_transcript(prompt: str, vars_: dict) -> str:
    t = vars_.get("transcript") if isinstance(vars_, dict) else None
    if isinstance(t, str) and t.strip():
        if t.startswith("file://"):
            with open(t[len("file://"):], encoding="utf-8") as f:
                return f.read()
        return t
    if MARKER in prompt:
        return prompt.split(MARKER, 1)[1].strip()
    return prompt


def render(transcript: str) -> str:
    with open(PROMPT_PATH, encoding="utf-8") as f:
        tmpl = f.read()
    return tmpl.replace(PLACEHOLDER, transcript)


def run(prompt: str, vars_: dict) -> str:
    return chat(render(get_transcript(prompt, vars_)))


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
