"""D49 演示服务：把三个已验证场景的 chat() 暴露成 HTTP 接口。

只做转发，不改 routes/ 下的任何路由：
- POST /api/ticket   {"text": "<工单原文>"}
- POST /api/resume   {"text": "<简历原文>", "jd": "<可选，默认 samples/resume/jd.md>"}
- POST /api/invoice  {"text": "<OCR 文本>"}
- GET  /api/health   前端用它判断是否进入实时模式
- GET  /             返回单文件页面 demo/index.html

模型调用复用 routes.ticket_a / resume_a / invoice_a 的 chat()，
请求姿势、模型名、temperature、超时与重试都与跑批时一致。
"""
import json
import os
import re
import sys
import threading
import time
import uuid
from collections import deque
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, File, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "routes"))
sys.path.insert(0, str(ROOT / "demo"))

import ingest  # noqa: E402

from ticket_a import chat as ticket_chat  # noqa: E402
from resume_a import chat as resume_chat  # noqa: E402
from invoice_a import chat as invoice_chat  # noqa: E402

PROMPT_DIR = ROOT / "prompts"
JD_PATH = ROOT / "samples" / "resume" / "jd.md"

TICKET_TPL = (PROMPT_DIR / "ticket_a.txt").read_text(encoding="utf-8")
RESUME_TPL = (PROMPT_DIR / "resume_a.txt").read_text(encoding="utf-8")
INVOICE_TPL = (PROMPT_DIR / "invoice_a.txt").read_text(encoding="utf-8")

FENCE_RE = re.compile(r"^\s*```[a-zA-Z]*\s*$", re.MULTILINE)

app = FastAPI(title="decide-kit demo", version="d49")

# 仅本地演示：页面可能从 file:// 打开（Origin 为 null），因此放开来源。
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


_RATE = deque()          # 存 time.monotonic()
_RATE_LOCK = threading.Lock()
_RATE_MAX = 30           # 每分钟最多 30 次
_RATE_WINDOW = 60.0


def _rate_ok() -> bool:
    now = time.monotonic()
    with _RATE_LOCK:
        while _RATE and now - _RATE[0] > _RATE_WINDOW:
            _RATE.popleft()
        if len(_RATE) >= _RATE_MAX:
            return False
        _RATE.append(now)
        return True


class TextReq(BaseModel):
    text: str


class ResumeReq(BaseModel):
    text: str
    jd: str | None = None


def _parse_json(raw: str) -> dict:
    """模型输出应为单个 JSON 对象；容忍一层 ``` 围栏。"""
    txt = FENCE_RE.sub("", raw or "").strip()
    if txt.startswith("```"):
        lines = txt.splitlines()
        txt = "\n".join(lines[1:-1] if lines[-1].strip().startswith("```") else lines[1:]).strip()
    try:
        obj = json.loads(txt)
    except json.JSONDecodeError:
        start, end = txt.find("{"), txt.rfind("}")
        if start < 0 or end <= start:
            raise ValueError(f"模型输出不是 JSON：{raw[:200]!r}")
        obj = json.loads(txt[start:end + 1])
    if not isinstance(obj, dict):
        raise ValueError(f"模型输出顶层应为对象，实际 {type(obj).__name__}")
    return obj


def _run(kind: str, prompt: str, call) -> dict:
    t0 = time.perf_counter()
    try:
        raw = call(prompt)
        output = _parse_json(raw)
        return {
            "mode": "live",
            "ok": True,
            "kind": kind,
            "latency_ms": round((time.perf_counter() - t0) * 1000),
            "output": output,
            "raw": raw,
        }
    except Exception as e:  # noqa: BLE001
        return {
            "mode": "live",
            "ok": False,
            "kind": kind,
            "latency_ms": round((time.perf_counter() - t0) * 1000),
            "error": f"{type(e).__name__}: {e}",
        }


def handle_ticket(text: str) -> dict:
    prompt = TICKET_TPL.replace("{{ticket}}", text)
    return _run("ticket", prompt, ticket_chat)


def handle_resume(text: str, jd: str | None = None) -> dict:
    jd_text = (jd or "").strip() or JD_PATH.read_text(encoding="utf-8-sig")
    prompt = RESUME_TPL.replace("{{jd}}", jd_text).replace("{{resume}}", text)
    return _run("resume", prompt, resume_chat)


def handle_invoice(text: str) -> dict:
    prompt = INVOICE_TPL.replace("{{invoice}}", text)
    return _run("invoice", prompt, invoice_chat)


ROLES = ("ticket", "resume", "invoice")

# ---------------- 导入历史（本地持久化） ----------------
HISTORY_FILE = ROOT / "demo" / "data" / "import-history.json"
_HISTORY_LOCK = threading.Lock()
_HISTORY_MAX = 200          # 每个岗位最多保留 200 条，超出丢最旧


def _history_empty() -> dict:
    return {"version": 1, "invoice": [], "resume": [], "ticket": []}


def _history_load_unlocked() -> dict:
    """调用方必须已持有 _HISTORY_LOCK。损坏时不抛异常：改名 .bak 后重建。"""
    if not HISTORY_FILE.exists():
        return _history_empty()
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("顶层不是对象")
    except Exception:  # noqa: BLE001
        try:
            HISTORY_FILE.replace(HISTORY_FILE.with_name(HISTORY_FILE.name + ".bak"))
        except OSError:
            pass
        return _history_empty()
    base = _history_empty()
    for k in ("invoice", "resume", "ticket"):
        if isinstance(data.get(k), list):
            base[k] = data[k]
    return base


def _history_save_unlocked(data: dict) -> None:
    """调用方必须已持有 _HISTORY_LOCK。先写 .tmp 再 os.replace。"""
    HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = HISTORY_FILE.with_name(HISTORY_FILE.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, HISTORY_FILE)


def _history_append(role: str, body: dict, text: str) -> str | None:
    """成功导入后落盘一条，返回记录 id；写盘失败不影响主流程。"""
    item = {
        "id": "imp-" + uuid.uuid4().hex[:12],
        "role": role,
        "name": body.get("name") or "",
        "kind": body.get("kind") or "",
        "chars": body.get("chars") or 0,
        "pile": body.get("pile") or "",
        "latency_ms": body.get("latency_ms") or 0,
        "output": body.get("output") or {},
        "text": (text or "")[:6000],
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    try:
        with _HISTORY_LOCK:
            data = _history_load_unlocked()
            data[role].append(item)
            if len(data[role]) > _HISTORY_MAX:
                data[role] = data[role][-_HISTORY_MAX:]
            _history_save_unlocked(data)
    except Exception:  # noqa: BLE001
        return None
    return item["id"]


def _history_sorted(items: list) -> list:
    return sorted(items, key=lambda x: str(x.get("created_at") or ""), reverse=True)


def _history_role_error(role: str) -> JSONResponse:
    return JSONResponse(
        status_code=400,
        content={"ok": False, "error": f"未知岗位 {role}，可选 {', '.join(ROLES)}, all"},
    )


INVOICE_REQUIRED = (
    "invoice_no", "issue_date", "seller", "buyer",
    "amount_excl_tax", "tax", "total", "items",
)


def _blank(v) -> bool:
    if v is None:
        return True
    if isinstance(v, str):
        return not v.strip()
    if isinstance(v, (list, dict, tuple)):
        return len(v) == 0
    return False


def _truthy(v) -> bool:
    if v is True:
        return True
    if isinstance(v, str):
        return v.strip().lower() in {"true", "yes", "是", "1"}
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v == 1
    return False


def _pile(role: str, result: dict) -> str:
    """后端统一算分流结果，任何字段读不出来都不许崩。"""
    try:
        if not result.get("ok"):
            return "error"
        out = result.get("output")
        if not isinstance(out, dict):
            return "error"
        if role == "invoice":
            if _truthy(out.get("conflict")):
                return "review"
            if any(_blank(out.get(k)) for k in INVOICE_REQUIRED):
                return "review"
            return "auto"
        if role == "resume":
            decision = str(out.get("decision") or "").strip()
            if not decision:
                return "review"
            if "待定" in decision or "不确定" in decision:
                return "review"
            if "不进面" in decision or "进面" in decision:
                return "auto"
            return "review"
        if role == "ticket":
            return "auto" if float(out.get("confidence") or 0) >= 0.9 else "review"
        return "review"
    except Exception:  # noqa: BLE001
        return "review"


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "service": "decide-kit-demo",
        "routes": ["ticket", "resume", "invoice"],
        "batch": True,
        "supported": sorted(ingest.SUPPORTED),
        "rateLimit": {"max": _RATE_MAX, "windowSec": int(_RATE_WINDOW)},
    }


@app.post("/api/run/{role}")
async def api_run(role: str, file: UploadFile = File(...)):
    if not _rate_ok():
        return JSONResponse(
            status_code=429,
            content={
                "ok": False,
                "stage": "rate",
                "error": "请求过于频繁：每分钟最多 30 次，请等一会儿再试",
            },
        )
    if role not in ROLES:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": f"未知岗位 {role}，可选 {', '.join(ROLES)}"},
        )
    name = file.filename or ""
    data = await file.read()
    try:
        text, kind = ingest.extract(name, data)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "stage": "ingest", "name": name, "error": str(e)}

    if role == "ticket":
        result = handle_ticket(text)
    elif role == "resume":
        result = handle_resume(text)
    else:
        result = handle_invoice(text)

    ok = bool(result.get("ok"))
    body = {
        "ok": ok,
        "stage": "done" if ok else "model",
        "name": name,
        "kind": kind,
        "chars": len(text),
        "pile": _pile(role, result),
        "latency_ms": result.get("latency_ms", 0),
        "raw": result.get("raw", ""),
        "text": text[:6000],
    }
    if ok:
        body["output"] = result.get("output")
        new_id = _history_append(role, body, text)
        if new_id:
            body["id"] = new_id
    else:
        body["error"] = result.get("error")
    return body


@app.get("/api/history/{role}")
def api_history(role: str):
    if role not in ROLES and role != "all":
        return _history_role_error(role)
    with _HISTORY_LOCK:
        data = _history_load_unlocked()
    if role == "all":
        return {"ok": True, "groups": {r: _history_sorted(data[r]) for r in ROLES}}
    return {"ok": True, "items": _history_sorted(data[role])}


@app.delete("/api/history/{role}")
def api_history_clear(role: str):
    if role not in ROLES and role != "all":
        return _history_role_error(role)
    targets = ROLES if role == "all" else (role,)
    with _HISTORY_LOCK:
        data = _history_load_unlocked()
        removed = sum(len(data[t]) for t in targets)
        for t in targets:
            data[t] = []
        _history_save_unlocked(data)
    return {"ok": True, "removed": removed}


@app.delete("/api/history/{role}/{eid}")
def api_history_delete_one(role: str, eid: str):
    if role not in ROLES:
        return _history_role_error(role)
    with _HISTORY_LOCK:
        data = _history_load_unlocked()
        before = len(data[role])
        data[role] = [x for x in data[role] if str(x.get("id")) != eid]
        removed = before - len(data[role])
        if removed:
            _history_save_unlocked(data)
    if not removed:
        return JSONResponse(status_code=404, content={"ok": False, "error": "记录不存在"})
    return {"ok": True, "removed": removed}


@app.post("/api/ticket")
def api_ticket(req: TextReq):
    r = handle_ticket(req.text)
    return r if r["ok"] else JSONResponse(status_code=502, content=r)


@app.post("/api/resume")
def api_resume(req: ResumeReq):
    r = handle_resume(req.text, req.jd)
    return r if r["ok"] else JSONResponse(status_code=502, content=r)


@app.post("/api/invoice")
def api_invoice(req: TextReq):
    r = handle_invoice(req.text)
    return r if r["ok"] else JSONResponse(status_code=502, content=r)


@app.get("/")
def index():
    return FileResponse(
        ROOT / "demo" / "index.html",
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "no-store, must-revalidate", "Pragma": "no-cache"},
    )
