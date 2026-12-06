"""D5c 路线 A：直接改数据（单次网关调用）。

接入方式同 contract_a.py：
- exec provider：python routes/sheet_a.py <prompt> <options_json> <context_json>
- python provider：promptfoo 调 call_api(prompt, options, context) -> {"output": ...}

表格内容取自 vars.table（promptfoo 已把 file:// 解析成文本）；若变量拿不到，
就退回使用渲染后的 prompt 本身（promptfoo 渲染 {{table}} 后表格已在 prompt 里）。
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
PLACEHOLDER = "{{table}}"


def _log_llm(model: str, payload: dict, content: str) -> None:
    """D37 旁路日志：记录 finish_reason / usage；任何异常都吞掉，不影响请求本身。"""
    try:
        usage = payload.get("usage") or {}
        details = usage.get("completion_tokens_details") or {}
        choice = (payload.get("choices") or [{}])[0] or {}
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "route": "sheet_a",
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


def read_table_var(vars_):
    """vars.table 可能是文件全文，也可能是 file:// 引用。"""
    t = vars_.get("table") if isinstance(vars_, dict) else None
    if not isinstance(t, str) or not t.strip():
        return None
    t = t.strip()
    if t.startswith("file://"):
        t = t[len("file://"):]
    # 单行且指向真实文件时按路径读取；否则视为表格正文
    if "\n" not in t and os.path.isfile(t):
        with open(t, encoding="utf-8") as f:
            return f.read()
    return t


def extract_table_block(text: str) -> str:
    """从渲染后的 prompt 里截取最长的一段 Markdown 表格（连续的 | 开头行）。"""
    lines = text.splitlines()
    best = []
    i, n = 0, len(lines)
    while i < n:
        if lines[i].lstrip().startswith("|"):
            j = i
            block = []
            while j < n and lines[j].lstrip().startswith("|"):
                block.append(lines[j])
                j += 1
            if len(block) > len(best):
                best = block
            i = j
        else:
            i += 1
    return "\n".join(best)


def resolve_prompt(prompt: str, vars_) -> str:
    """优先用 vars.table 填 {{table}}；拿不到时保留渲染后的 prompt（表格已在内）。"""
    table = read_table_var(vars_)
    if table is not None and PLACEHOLDER in prompt:
        return prompt.replace(PLACEHOLDER, table)
    if table is not None and PLACEHOLDER not in prompt:
        return prompt
    if PLACEHOLDER in prompt:
        block = extract_table_block(prompt)
        if block:
            return prompt.replace(PLACEHOLDER, block)
    return prompt


def run(prompt: str, vars_) -> str:
    return chat(resolve_prompt(prompt, vars_))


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
