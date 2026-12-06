"""D10b 路线 A（resume-direct）：JD + 简历一次给模型，由模型直接打分。

请求姿势照抄 routes/contract_a.py：网关 127.0.0.1:3425 / Bearer magpie /
workbuddy/deepseek-v4.1-flash / temperature 0 / max_tokens 8000 /
reasoning_effort=none（顶层） / 超时 180s / 失败重试 1 次。

promptfoo 传入的 prompt 已把 {{jd}} / {{resume}} 渲染好；若直接调用且仍是占位符，
则用 vars.jd / vars.resume（可能是 file:// 引用）兜底。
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

ROOT = Path(__file__).resolve().parent.parent


def _log_llm(model: str, payload: dict, content: str) -> None:
    """D37 旁路日志：记录 finish_reason / usage；任何异常都吞掉，不影响请求本身。"""
    try:
        usage = payload.get("usage") or {}
        details = usage.get("completion_tokens_details") or {}
        choice = (payload.get("choices") or [{}])[0] or {}
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "route": "resume_a",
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


def chat(content: str, *, with_usage: bool = False):
    """发一次 user 消息；默认只返回 content 字符串，with_usage 时返回 (content, usage)。

    provider 不回传 usage 时返回 {"usage_missing": True}，不假装是 0。
    超时/网络/HTTP 错误重试 1 次。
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
            if not with_usage:
                return content
            usage = payload.get("usage")
            if not isinstance(usage, dict):
                return content, {"usage_missing": True}
            details = usage.get("completion_tokens_details") or {}
            prompt_tokens = int(usage.get("prompt_tokens") or 0)
            completion_tokens = int(usage.get("completion_tokens") or 0)
            return content, {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "reasoning_tokens": int(details.get("reasoning_tokens") or 0),
                "total_tokens": int(
                    usage.get("total_tokens") or prompt_tokens + completion_tokens
                ),
            }
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:500]
            last_err = f"HTTPError {e.code}: {detail}"
        except Exception as e:  # noqa: BLE001
            last_err = f"{type(e).__name__}: {e}"
        if attempt == 0:
            time.sleep(2)
    raise RuntimeError(last_err)


def read_var(vars_, key: str) -> str:
    """vars[key] 可能是正文，也可能是 file:// 引用。"""
    v = vars_.get(key) if isinstance(vars_, dict) else None
    if not isinstance(v, str):
        return ""
    if v.startswith("file://"):
        p = Path(v[len("file://"):])
        if not p.is_absolute():
            p = ROOT / p
        try:
            return p.read_text(encoding="utf-8-sig")
        except OSError:
            return ""
    return v


def render(prompt: str, vars_) -> str:
    if "{{jd}}" in prompt:
        prompt = prompt.replace("{{jd}}", read_var(vars_, "jd"))
    if "{{resume}}" in prompt:
        prompt = prompt.replace("{{resume}}", read_var(vars_, "resume"))
    return prompt


def run(prompt: str, vars_) -> str:
    return chat(render(prompt, vars_))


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
