"""D3c 路线 B2：两段式 + 风险分级口径（校准版）。

逻辑与 contract_b.py 完全相同（两次网关调用），差别仅两处：
1. 第二阶段提示词在「输出规则」之前原样插入「风险分级口径」（与 A2 同一段文字）。
2. 第一阶段 max_tokens 提到 16000（诊断 edge-02 是否截断）。contract_a.chat() 不接受
   max_tokens 参数，故此处自写 chat_big()，不改 contract_a.py。第二阶段仍用 chat()（8000）。
不修改 contract_a.py / contract_b.py / prompts/。
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from contract_a import chat, _read_input, BASE_URL, API_KEY, MODEL, TIMEOUT  # noqa: E402
from contract_b import STAGE1_TMPL, STAGE2_TMPL, get_contract  # noqa: E402
from contract_a2 import CALIB  # noqa: E402

STAGE1_MAX_TOKENS = 16000

_ANCHOR = "输出规则（必须严格遵守）："
assert _ANCHOR in STAGE2_TMPL
STAGE2_CALIB_TMPL = STAGE2_TMPL.replace(_ANCHOR, CALIB + "\n" + _ANCHOR, 1)


def _log_llm(model: str, payload: dict, content: str) -> None:
    """D37 旁路日志：记录 finish_reason / usage；任何异常都吞掉，不影响请求本身。"""
    try:
        usage = payload.get("usage") or {}
        details = usage.get("completion_tokens_details") or {}
        choice = (payload.get("choices") or [{}])[0] or {}
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "route": "contract_b2",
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


def chat_big(content: str, max_tokens: int = STAGE1_MAX_TOKENS) -> str:
    """同 contract_a.chat()，仅 max_tokens 可配；超时/网络/HTTP 错误重试 1 次。"""
    body = {
        "model": MODEL,
        "messages": [{"role": "user", "content": content}],
        "max_tokens": max_tokens,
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


def stage1(contract: str):
    """返回 (clauses_list, None) 或 (None, error_text)。非法 JSON 重试一次。"""
    prompt = STAGE1_TMPL.replace("{contract}", contract)
    last = None
    for _ in range(2):
        raw = chat_big(prompt)
        try:
            arr = json.loads(raw.strip())
            if isinstance(arr, list):
                return arr, None
            last = "STAGE1_NOT_ARRAY: " + raw
        except Exception as e:  # noqa: BLE001
            last = f"STAGE1_INVALID_JSON ({e}): " + raw
    return None, last


def run(prompt: str, vars_: dict) -> str:
    contract = get_contract(prompt, vars_)
    clauses, err = stage1(contract)
    if err is not None:
        return err
    p2 = STAGE2_CALIB_TMPL.format(clauses=json.dumps(clauses, ensure_ascii=False, indent=1))
    return chat(p2)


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
