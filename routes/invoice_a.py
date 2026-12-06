"""D8b 路线 A（invoice-raw）：把 OCR 文本原样交给模型抽取，不做任何清洗。

请求姿势与 routes/contract_a.py 一致：
网关 http://127.0.0.1:3425/v1/chat/completions、model workbuddy/deepseek-v4.1-flash、
temperature 0、max_tokens 8000、顶层 reasoning_effort=none、超时 180、失败重试 1 次。

唯一的非模型处理是去掉样本文件里的 GT 注释行与 ```text 代码围栏——那是评测元数据，
不属于 OCR 正文；OCR 正文的噪声（错位、遮挡、换行切断等）原样保留。

兼容两种 promptfoo 接入方式：
- exec provider：python routes/invoice_a.py <prompt> <options_json> <context_json>，stdout 即输出；
- python provider：call_api(prompt, options, context) 返回 {"output": ...}。
可单独调用：from routes.invoice_a import extract_ocr, load_ocr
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

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = ROOT / "samples" / "invoice" / "test"
PROMPT_PATH = ROOT / "prompts" / "invoice_a.txt"
PLACEHOLDER = "{{invoice}}"

GT_COMMENT_RE = re.compile(r"^\s*<!--.*?-->\s*", re.DOTALL)
FENCE_RE = re.compile(r"^\s*```[a-zA-Z]*\s*$", re.MULTILINE)


def extract_ocr(text: str) -> str:
    """去掉评测元数据（GT 注释、代码围栏），返回纯 OCR 文本；不做其它改写。"""
    t = GT_COMMENT_RE.sub("", str(text), count=1)
    t = FENCE_RE.sub("", t)
    return t.strip()


def read_sample_file(sample: str) -> str:
    path = SAMPLE_DIR / (sample if sample.endswith(".md") else sample + ".md")
    with open(path, encoding="utf-8-sig") as f:
        return f.read()


def load_ocr(prompt: str, vars_: dict) -> str:
    """按 sample 名读原样本；拿不到再退回 vars.invoice；最后退回已渲染的 prompt。"""
    sample = str(vars_.get("sample") or "").strip()
    raw = None
    if sample:
        try:
            raw = read_sample_file(sample)
        except OSError:
            raw = None
    if raw is None:
        raw = vars_.get("invoice")
    if not raw:
        raw = prompt
    return extract_ocr(raw)


def build_prompt(prompt: str, vars_: dict) -> str:
    """用模板重建 prompt，避免把 GT 注释带进模型输入。"""
    try:
        template = PROMPT_PATH.read_text(encoding="utf-8")
    except OSError:
        return prompt
    if PLACEHOLDER not in template:
        return prompt
    return template.replace(PLACEHOLDER, load_ocr(prompt, vars_))


def _log_llm(model: str, payload: dict, content: str) -> None:
    """D37 旁路日志：记录 finish_reason / usage；任何异常都吞掉，不影响请求本身。"""
    try:
        usage = payload.get("usage") or {}
        details = usage.get("completion_tokens_details") or {}
        choice = (payload.get("choices") or [{}])[0] or {}
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "route": "invoice_a",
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


def run(prompt: str, vars_) -> str:
    return chat(build_prompt(prompt, vars_))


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
