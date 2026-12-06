"""D49 演示服务：把三个已验证场景的 chat() 暴露成 HTTP 接口。

只做转发，不改 routes/ 下的任何路由：
- POST /api/ticket   {"text": "<工单原文>"}
- POST /api/resume   {"text": "<简历原文>", "jd": "<岗位说明，必填>"}
- POST /api/invoice  {"text": "<OCR 文本>"}
- GET  /api/health   前端用它判断是否进入实时模式
- GET  /             返回单文件页面 demo/index.html

模型调用复用 routes.ticket_a / resume_a / invoice_a 的 chat()，
请求姿势、模型名、temperature、超时与重试都与跑批时一致。
"""
import copy
import hashlib
import json
import logging
import math
import mimetypes
import os
import re
import sqlite3
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "routes"))
sys.path.insert(0, str(ROOT / "demo"))

import ingest  # noqa: E402
import metrics  # noqa: E402
import redact  # noqa: E402
import store  # noqa: E402
import volenc  # noqa: E402
from breaker import Breaker  # noqa: E402

from ticket_a import chat as ticket_chat  # noqa: E402
from resume_a import chat as resume_chat  # noqa: E402
from invoice_a import chat as invoice_chat  # noqa: E402

PROMPT_DIR = ROOT / "prompts"
PRICING_FILE = ROOT / "config" / "pricing.yaml"

# 岗位级隔离：某个岗位连续失败只断它自己，不连坐其它岗位。
_BREAKERS = {
    "invoice": Breaker(),
    "resume": Breaker(),
    "ticket": Breaker(),
}
_CIRCUIT_STATES = {"closed": 0, "open": 1, "half_open": 2}


def _circuit_gauge(role: str) -> None:
    metrics.set_gauge(
        "decidekit_circuit_state", _CIRCUIT_STATES[_BREAKERS[role].state], role=role
    )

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


# ---------------- 可观测性：Prometheus 指标 + 结构化 JSONL 日志 ----------------
LOG_DIR = Path(
    os.environ.get("DECIDEKIT_LOG_DIR") or (ROOT / "demo" / "data" / "logs")
)
_LOG = logging.getLogger("decidekit")
_LOG.setLevel(logging.INFO)
_LOG.propagate = False
if not _LOG.handlers:
    _formatter = logging.Formatter("%(message)s")
    _stream = logging.StreamHandler()   # 默认写到 stderr
    _stream.setFormatter(_formatter)
    _LOG.addHandler(_stream)
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        _file = logging.FileHandler(LOG_DIR / "app.jsonl", encoding="utf-8")
        _file.setFormatter(_formatter)
        _LOG.addHandler(_file)
    except Exception:  # noqa: BLE001  目录不可写时只保留 stderr，不影响启动
        pass


def _log_event(event: dict) -> None:
    """一行一条 JSON；写日志失败绝不影响请求。"""
    try:
        line = {"ts": datetime.now().isoformat(timespec="milliseconds"), **event}
        _LOG.info(json.dumps(line, ensure_ascii=False, separators=(",", ":")))
    except Exception:  # noqa: BLE001
        pass


# ---------------- 启动门禁：数据目录必须位于加密卷 ----------------
DATA_DIR = ROOT / "demo" / "data"


def _volume_gate(check=volenc.check, environ=None) -> dict:
    """判定数据目录所在卷是否加密；要求门禁且无 ACK 时拒绝启动。

    未启用门禁时不调用检测：status=unknown 表示「没查」，不假装 encrypted。
    """
    env = os.environ if environ is None else environ
    required = (env.get("DECIDEKIT_REQUIRE_ENCRYPTED_VOLUME") or "").strip() == "1"
    if not required:
        return {
            "required": False,
            "status": "unknown",
            "acked": False,
            "detail": "门禁未启用，未检测卷加密状态",
        }
    res = check(str(DATA_DIR))
    status = res.get("status")
    if status not in ("encrypted", "plain", "unknown"):
        status = "unknown"
    detail = str(res.get("detail") or "")
    if status == "encrypted":
        return {"required": True, "status": status, "acked": False, "detail": detail}
    if (env.get("DECIDEKIT_ENCRYPTED_VOLUME_ACK") or "").strip() == "1":
        try:
            _LOG.warning(json.dumps({
                "ts": datetime.now().isoformat(timespec="milliseconds"),
                "event": "volume_gate",
                "level": "WARNING",
                "status": status,
                "acked": True,
                "detail": detail,
            }, ensure_ascii=False, separators=(",", ":")))
        except Exception:  # noqa: BLE001
            pass
        return {"required": True, "status": status, "acked": True, "detail": detail}
    reason = "数据目录未加密" if status == "plain" else "无法确认数据目录是否加密"
    print(
        f"拒绝启动：{reason}（{detail}）。请把数据目录放到 BitLocker/LUKS 加密卷上，"
        "或设置 DECIDEKIT_ENCRYPTED_VOLUME_ACK=1 显式承担风险。",
        file=sys.stderr,
    )
    sys.exit(2)


VOLUME_ENCRYPTION = _volume_gate()


@app.middleware("http")
async def _metrics_middleware(request: Request, call_next):
    t0 = time.perf_counter()
    response = await call_next(request)
    elapsed = time.perf_counter() - t0
    # 只用路由模板，未知路径归到 other：避免把用户输入原样做成标签。
    route = getattr(request.scope.get("route"), "path", "other")
    if not isinstance(route, str) or not route.startswith("/"):
        route = "other"
    metrics.inc(
        "decidekit_requests_total", route=route, status=str(response.status_code)
    )
    metrics.observe("decidekit_request_duration_seconds", elapsed, route=route)
    _log_event({
        "event": "http",
        "route": route,
        "status": response.status_code,
        "ms": round(elapsed * 1000),
    })
    return response


# ---------------- 身份与最小 RBAC ----------------
TOKENS_FILE = ROOT / "demo" / "data" / "tokens.json"


def _resolve_auth(tokens_exists: bool, env_value: str) -> tuple[bool, str]:
    """文件即开启：显式 off 才关；否则有令牌文件就开；两者皆无则关。

    返回 (是否开启, 来源)，来源用于 /api/health 的 auth_source 字段。
    """
    v = (env_value or "").strip().lower()
    if v == "off":
        return False, "env"
    if v == "on":
        return True, "env"
    if tokens_exists:
        return True, "tokens_file"
    return False, "none"


AUTH_ENABLED, AUTH_SOURCE = _resolve_auth(
    TOKENS_FILE.exists(), os.environ.get("DECIDEKIT_AUTH", "")
)
# 方法级权限矩阵：viewer 只读，operator 可跑单/改判，admin 额外可删。
PERMS = {
    "viewer": {"GET"},
    "operator": {"GET", "POST", "PATCH"},
    "admin": {"GET", "POST", "PATCH", "DELETE"},
}
DEMO_IDENTITY = {"name": "demo-user", "role": "admin"}


def _tokens_load() -> dict:
    """每次鉴权现读，改 tokens.json 无需重启；缺失或损坏一律当作空表。"""
    try:
        data = json.loads(TOKENS_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    return data if isinstance(data, dict) else {}


def _identify(authorization: str | None):
    """Bearer 令牌 → 身份 dict；AUTH=on 时缺失/无效返回 401。AUTH=off 恒为 demo 身份。"""
    if not AUTH_ENABLED:
        return dict(DEMO_IDENTITY)
    if not authorization or not authorization.lower().startswith("bearer "):
        return 401
    token = authorization[7:].strip()
    ident = _tokens_load().get(token)
    if (
        not isinstance(ident, dict)
        or not str(ident.get("name") or "").strip()
        or ident.get("role") not in PERMS
    ):
        return 401
    return {"name": str(ident["name"]).strip(), "role": ident["role"]}


def _auth_gate(request, method: str):
    """路由层统一闸门：返回 (身份, None) 或 (None, 错误响应)。"""
    ident = _identify(
        request.headers.get("Authorization") if request is not None else None
    )
    if ident == 401:
        return None, JSONResponse(
            status_code=401,
            content={"ok": False, "error": "缺少或无效的令牌"},
            headers={"WWW-Authenticate": "Bearer"},
        )
    if method not in PERMS[ident["role"]]:
        return None, JSONResponse(
            status_code=403,
            content={"ok": False, "error": "当前身份无权执行该操作"},
        )
    return ident, None


RATE_DB = Path(os.environ.get("DECIDEKIT_RATE_DB", ROOT / "demo" / "data" / "rate.db"))
RATE_MAX = 30            # 每分钟最多 30 次
RATE_WINDOW = 60

MAX_UPLOAD = 5 * 1024 * 1024   # 单文件上限，与文档承诺一致

# 复核用原件：按内容寻址落盘，目录可用环境变量覆盖（测试会改成临时目录）。
UPLOAD_DIR = Path(
    os.environ.get("DECIDEKIT_UPLOAD_DIR") or (ROOT / "demo" / "data" / "uploads")
)
_SHA_RE = re.compile(r"[0-9a-f]{16}")
_SAFE_EXT_RE = re.compile(r"\.[a-z0-9]{1,10}")
# 图片与 PDF 不接 OCR/解析：只保存原件，落一条「需人工」记录。
_NO_EXTRACT_EXT = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp",
                   ".tif", ".tiff", ".heic", ".pdf"}


def _rate_take(now: float | None = None) -> tuple[bool, int]:
    """跨进程配额：放行返回 (True, 0)，超限返回 (False, 到下一窗口的剩余秒数)。"""
    now = time.time() if now is None else now
    window_start = int(now // RATE_WINDOW) * RATE_WINDOW
    RATE_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(RATE_DB, timeout=10, isolation_level=None)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("BEGIN IMMEDIATE")   # 读→判断→写必须原子，跨进程亦然
        conn.execute(
            "CREATE TABLE IF NOT EXISTS rate("
            "window_start INTEGER PRIMARY KEY, hits INTEGER NOT NULL)"
        )
        row = conn.execute(
            "SELECT hits FROM rate WHERE window_start = ?", (window_start,)
        ).fetchone()
        hits = row[0] if row else 0
        if hits >= RATE_MAX:
            conn.rollback()
            return False, max(1, math.ceil(window_start + RATE_WINDOW - now))
        conn.execute(
            "INSERT INTO rate(window_start, hits) VALUES(?, 1) "
            "ON CONFLICT(window_start) DO UPDATE SET hits = hits + 1",
            (window_start,),
        )
        conn.execute(
            "DELETE FROM rate WHERE window_start < ?", (window_start - 604800,)
        )
        conn.commit()
        return True, 0
    finally:
        conn.close()


def _rate_error(wait: int) -> dict:
    return {
        "ok": False,
        "stage": "rate",
        "error": f"请求过于频繁：每分钟最多 30 次，请 {wait} 秒后再试",
        "retry_after": wait,
    }


class TextReq(BaseModel):
    text: str


class ResumeReq(BaseModel):
    text: str
    jd: str | None = None


class RegradeReq(BaseModel):
    fields: dict | None = None
    confirm: bool = False
    # operator 不再从请求体接收，身份一律由令牌决定。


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


def _model_name(call) -> str:
    """usage 表要记模型名；从聊天函数所属模块的 MODEL 常量取，取不到就空。"""
    module = sys.modules.get(getattr(call, "__module__", "") or "")
    return str(getattr(module, "MODEL", "") or "")


def _usage_int(usage, key: str) -> int:
    value = usage.get(key) if isinstance(usage, dict) else None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value)
    return 0


def _usage_missing(usage) -> bool:
    return not isinstance(usage, dict) or bool(usage.get("usage_missing"))


def _run(kind: str, prompt: str, call) -> dict:
    allowed, wait = _BREAKERS[kind].allow()
    _circuit_gauge(kind)
    if not allowed:
        metrics.inc("decidekit_breaker_rejected_total", role=kind)
        return {
            "ok": False,
            "stage": "breaker",
            "error": f"模型连续失败，已熔断，请 {wait} 秒后再试",
            "retry_after": wait,
        }
    t0 = time.perf_counter()
    usage = None
    try:
        try:
            res = call(prompt, with_usage=True)
        except TypeError:
            # 旧签名（测试桩 / 第三方聊天函数）不收 with_usage：按缺失计量，不假装 0。
            res = call(prompt)
        if isinstance(res, tuple):
            raw, usage = res
        else:
            raw, usage = res, {"usage_missing": True}
        latency_ms = round((time.perf_counter() - t0) * 1000)
        try:
            store.append_usage(kind, _model_name(call), usage, latency_ms)
        except Exception:  # noqa: BLE001
            pass  # 计量失败不影响模型结果本身
        output = _parse_json(raw)
        elapsed = time.perf_counter() - t0
        metrics.inc("decidekit_llm_calls_total", role=kind, result="ok")
        metrics.observe("decidekit_llm_duration_seconds", elapsed, role=kind)
        _log_event({
            "event": "llm",
            "role": kind,
            "ok": True,
            "ms": round(elapsed * 1000),
            "prompt_tokens": _usage_int(usage, "prompt_tokens"),
            "completion_tokens": _usage_int(usage, "completion_tokens"),
            "usage_missing": _usage_missing(usage),
        })
        _BREAKERS[kind].record_success()
        _circuit_gauge(kind)
        return {
            "mode": "live",
            "ok": True,
            "kind": kind,
            "latency_ms": latency_ms,
            "output": output,
            "raw": raw,
            "usage": usage,
        }
    except Exception as e:  # noqa: BLE001
        _BREAKERS[kind].record_failure()
        _circuit_gauge(kind)
        elapsed = time.perf_counter() - t0
        metrics.inc("decidekit_llm_calls_total", role=kind, result="error")
        metrics.observe("decidekit_llm_duration_seconds", elapsed, role=kind)
        metrics.inc(
            "decidekit_llm_failures_total", role=kind, reason=type(e).__name__
        )
        _log_event({
            "event": "llm",
            "role": kind,
            "ok": False,
            "ms": round(elapsed * 1000),
            "prompt_tokens": _usage_int(usage, "prompt_tokens"),
            "completion_tokens": _usage_int(usage, "completion_tokens"),
            "usage_missing": _usage_missing(usage),
        })
        return {
            "mode": "live",
            "ok": False,
            "kind": kind,
            "latency_ms": round((time.perf_counter() - t0) * 1000),
            "error": f"{type(e).__name__}: {e}",
            "usage": usage,
        }


REDACT_ENABLED = os.environ.get("DECIDEKIT_REDACT", "on").strip().lower() != "off"
_EMPTY_REDACTIONS = {"count": 0, "kinds": []}


def _redact(role: str, text: str) -> tuple[str, dict]:
    """送模前就地打码；开关关闭时原样返回，计数归零。"""
    if not REDACT_ENABLED:
        return text, dict(_EMPTY_REDACTIONS)
    return redact.redact_for(role, text)


def handle_ticket(text: str) -> dict:
    safe, redactions = _redact("ticket", text)
    prompt = TICKET_TPL.replace("{{ticket}}", safe)
    result = _run("ticket", prompt, ticket_chat)
    result["redactions"] = redactions
    return result


def handle_resume(text: str, jd: str | None = None) -> dict:
    jd_text = (jd or "").strip()
    if not jd_text:
        raise ValueError("缺少岗位说明（JD）：简历筛选必须指定目标岗位的 JD")
    safe, redactions = _redact("resume", text)
    prompt = RESUME_TPL.replace("{{jd}}", jd_text).replace("{{resume}}", safe)
    result = _run("resume", prompt, resume_chat)
    result["redactions"] = redactions
    return result


def handle_invoice(text: str) -> dict:
    safe, redactions = _redact("invoice", text)
    prompt = INVOICE_TPL.replace("{{invoice}}", safe)
    result = _run("invoice", prompt, invoice_chat)
    result["redactions"] = redactions
    return result


ROLES = ("ticket", "resume", "invoice")

# ---------------- 导入历史（本地持久化） ----------------
HISTORY_FILE = ROOT / "demo" / "data" / "import-history.json"
AUDIT_FILE = ROOT / "demo" / "data" / "audit.jsonl"
_HISTORY_LOCK = threading.Lock()
_HISTORY_MAX = 200          # 每个岗位最多保留 200 条，超出丢最旧
RETENTION_DAYS = int(os.environ.get("DECIDEKIT_RETENTION_DAYS", "90"))
PURGE_THROTTLE_SEC = 60     # 只读流量下也清理，但最多每分钟扫一次
_last_purge_at = 0.0


def _history_empty() -> dict:
    return {"version": 1, "invoice": [], "resume": [], "ticket": []}


def _history_load_unlocked() -> dict:
    """从 SQLite 读出三个岗位的记录；顺序由 SQL 的 created_at DESC 决定。"""
    data = _history_empty()
    for role in ROLES:
        data[role] = store.list_records(role)
    return data


def _history_save_unlocked(data: dict) -> None:
    """把整份 dict 写回 SQLite（夹具/测试用；线上写路径走单条 upsert）。"""
    for role in ROLES:
        store.delete_all(role)
        for item in data.get(role) or []:
            if isinstance(item, dict) and item.get("id"):
                store.upsert_record(role, item)


def _safe_suffix(name: str) -> str:
    """只取最后一段小写后缀用于拼文件名，挡住路径与奇怪字符。"""
    suffix = Path(str(name or "")).suffix.lower()
    return suffix if _SAFE_EXT_RE.fullmatch(suffix) else ".bin"


def _doc_path(sha: str, name: str) -> Path:
    return UPLOAD_DIR / (sha + _safe_suffix(name))


_DOC_MIME_BY_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".pdf": "application/pdf",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".txt": "text/plain",
    ".log": "text/plain",
    ".csv": "text/csv",
    ".json": "application/json",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def _doc_mime(name: str, mime: str | None) -> str | None:
    """记录的 doc_mime 可能是入库时猜的 octet-stream；响应时按后缀兜底，不改记录。"""
    if mime and mime != "application/octet-stream":
        return mime
    return _DOC_MIME_BY_EXT.get(_safe_suffix(name), mime or "application/octet-stream")


def _save_doc(name: str, data: bytes, mime: str | None = None) -> dict:
    """按 sha256 前 16 位保存原件；同 sha 已存在就不重写。

    保存失败只记日志、返回空 dict，不阻断本次导入（复核原件缺失好过整单失败）。
    """
    if not data or len(data) > MAX_UPLOAD:
        return {}
    digest = hashlib.sha256(data).hexdigest()[:16]
    path = _doc_path(digest, name)
    try:
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, path)
    except OSError as e:
        _log_event({"event": "doc_save_failed", "error": str(e)})
        return {}
    return {
        "doc_sha": digest,
        "doc_name": str(name or ""),
        "doc_mime": (
            mime or mimetypes.guess_type(str(name or ""))[0]
            or "application/octet-stream"
        ),
        "doc_bytes": len(data),
    }


def _doc_refs() -> set[str]:
    try:
        return {
            str(r.get("doc_sha")) for r in store.list_records() if r.get("doc_sha")
        }
    except Exception:  # noqa: BLE001  读不到就当没有引用，宁可不删也不误删
        return set()


def _remove_doc_files(sha: str) -> None:
    """删掉某个 sha 的所有原件；删不掉只记日志，绝不影响调用方的删除操作。"""
    try:
        paths = list(UPLOAD_DIR.glob(str(sha) + ".*"))
    except OSError as e:
        _log_event({"event": "doc_cleanup_failed", "sha": str(sha), "error": str(e)})
        return
    for path in paths:
        try:
            path.unlink()
        except OSError as e:
            _log_event({
                "event": "doc_cleanup_failed",
                "sha": str(sha),
                "file": path.name,
                "error": str(e),
            })


def _drop_unreferenced_docs(before: set[str]) -> None:
    """删除前后对比引用集合：只清掉已经没有任何记录指向的原件。"""
    for sha in before - _doc_refs():
        _remove_doc_files(sha)


def _cleanup_doc(sha) -> None:
    """单条删除后调用：仍被其它记录引用（内容去重）就保留文件。"""
    sha = str(sha or "")
    if _SHA_RE.fullmatch(sha) and sha not in _doc_refs():
        _remove_doc_files(sha)


def _audit_append(line: dict) -> bool:
    """写一条审计；失败只返回 False，由调用方决定是否上报。"""
    try:
        store.append_audit(line)
    except Exception:  # noqa: BLE001
        return False
    return True


def _purge_expired_unlocked(now: datetime | None = None) -> int:
    """删除早于留存期的记录并返回条数；留存期按最后活动时间算。"""
    now = now or datetime.now()
    cutoff = now - timedelta(days=RETENTION_DAYS)
    before_docs = _doc_refs()
    removed = store.purge_before(cutoff.isoformat(timespec="seconds"))
    if removed:
        _drop_unreferenced_docs(before_docs)
        _audit_append({
            "ts": now.isoformat(timespec="seconds"),
            "action": "purge",
            "removed": removed,
            "retention_days": RETENTION_DAYS,
        })
    return removed


def _migrate_history() -> None:
    """幂等迁移：库为空时把旧 JSON 逐条灌进 records，然后把源文件改名保留。"""
    if not HISTORY_FILE.exists():
        return
    if store.list_records():
        return
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("顶层不是对象")
    except Exception as e:  # noqa: BLE001
        print(f"[migrate] 读取 {HISTORY_FILE} 失败，跳过：{e}", file=sys.stderr)
        return
    moved = 0
    for role in ROLES:
        for item in data.get(role) or []:
            if isinstance(item, dict) and item.get("id"):
                store.upsert_record(role, item)
                moved += 1
    target = HISTORY_FILE.with_name(HISTORY_FILE.name + ".migrated")
    try:
        os.replace(HISTORY_FILE, target)
    except OSError as e:
        print(f"[migrate] 源文件改名失败（数据已迁移）：{e}", file=sys.stderr)
        return
    print(f"[migrate] {moved} 条已迁入 SQLite，源文件改为 {target.name}", file=sys.stderr)


def _purge_expired(now: datetime | None = None) -> int:
    with _HISTORY_LOCK:
        return _purge_expired_unlocked(now)


def _purge_throttled(now: float | None = None) -> int:
    """按单调时钟节流：60 秒内重复调用直接跳过，避免查询每次都扫库。"""
    global _last_purge_at
    now = time.monotonic() if now is None else now
    if now - _last_purge_at < PURGE_THROTTLE_SEC:
        return 0
    _last_purge_at = now
    return _purge_expired()


@app.on_event("startup")
def _migrate_on_startup() -> None:
    _migrate_history()


@app.on_event("startup")
def _import_audit_on_startup() -> None:
    """历史 JSONL 一次性幂等导入；源文件原样保留作为证据。"""
    if not AUDIT_FILE.exists():
        return
    try:
        n = store.import_audit_jsonl(AUDIT_FILE)
    except Exception as e:  # noqa: BLE001
        print(f"[audit] 导入 {AUDIT_FILE} 失败，跳过：{e}", file=sys.stderr)
        return
    print(f"[audit] {n} 条历史审计已导入 SQLite", file=sys.stderr)


@app.on_event("startup")
def _purge_on_startup() -> None:
    _purge_expired()


@app.on_event("startup")
def _auth_warn_on_startup() -> None:
    if AUTH_SOURCE == "none":
        print("[warn] auth disabled: no tokens file", file=sys.stderr)


def _history_append(role: str, body: dict, text: str) -> str | None:
    """成功导入后落盘一条，返回记录 id；写盘失败返回 None，由调用方决定是否报错。"""
    text = text or ""
    # 存储边界自己兜底：无论调用方传原文还是已脱敏文本，落库前都再过一遍（幂等）。
    safe, redactions = _redact(role, text)
    redactions = body.get("redactions") or redactions
    item = {
        "id": "imp-" + uuid.uuid4().hex[:12],
        "role": role,
        "name": body.get("name") or "",
        "kind": body.get("kind") or "",
        "chars": body.get("chars") or 0,
        "pile": body.get("pile") or "",
        "latency_ms": body.get("latency_ms") or 0,
        "usage": body.get("usage") or {},
        "output": body.get("output") or {},
        "conflicts": body.get("conflicts") or [],
        "redactions": redactions,
        "text": safe[:2000],
        "text_truncated": len(safe) > 2000,
        "text_redacted": safe != (text or ""),
        # 原件只记元数据；二进制在 UPLOAD_DIR，payload 里不塞大字段。
        "doc_sha": body.get("doc_sha") or "",
        "doc_name": body.get("doc_name") or "",
        "doc_mime": body.get("doc_mime") or "",
        "doc_bytes": body.get("doc_bytes") or 0,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    try:
        with _HISTORY_LOCK:
            before_docs = _doc_refs()
            store.upsert_record(role, item)
            # 超出每岗位上限的部分丢掉最旧的（list 已是 created_at DESC）。
            for extra in store.list_records(role)[_HISTORY_MAX:]:
                store.delete_one(role, extra["id"])
            _drop_unreferenced_docs(before_docs)
            try:
                _purge_expired_unlocked()
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        return None
    return item["id"]


def _history_sorted(items: list, role: str | None = None) -> list:
    rows = sorted(items, key=lambda x: str(x.get("created_at") or ""), reverse=True)
    if role == "invoice":
        # 老记录可能没有 conflicts 字段：按 output 重算后再返回，避免显示成"无冲突"。
        for row in rows:
            out = row.get("output")
            row["conflicts"] = _invoice_selfcheck(out if isinstance(out, dict) else {})
    return rows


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


_AMOUNT_NOISE_RE = re.compile(r"[¥￥$,，\s]")
_AMOUNT_UNIT_RE = re.compile(r"(元|圆|人民币|CNY|RMB)$", re.IGNORECASE)


def _amount(v) -> float | None:
    """把 "¥1,234.00" / "1,234.00元" / "￥1060" 之类解析成数字；解析不了返回 None。"""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        f = float(v)
        return f if math.isfinite(f) else None
    if not isinstance(v, str):
        return None
    s = _AMOUNT_UNIT_RE.sub("", _AMOUNT_NOISE_RE.sub("", v.strip())).strip()
    try:
        f = float(s)
    except ValueError:
        return None
    # NaN 与 ±Infinity 与任何数比较都不成立，必须在入口拒掉，否则会被当成平账。
    return f if math.isfinite(f) else None


def _invoice_selfcheck(out: dict) -> list[str]:
    """独立校验发票金额自洽，返回冲突说明（空列表=通过）。任何输入都不许抛异常。"""
    issues = []
    values = {}
    for key, label in (
        ("amount_excl_tax", "不含税金额"),
        ("tax", "税额"),
        ("total", "价税合计"),
    ):
        value = _amount(out.get(key))
        if value is None:
            issues.append(f"{label}无法解析：{out.get(key)!r}")
        else:
            values[key] = value
    if len(values) == 3:
        diff = values["amount_excl_tax"] + values["tax"] - values["total"]
        if abs(diff) > 0.01:
            issues.append(
                f"金额不平：不含税 {values['amount_excl_tax']:.2f} + "
                f"税额 {values['tax']:.2f} ≠ 合计 {values['total']:.2f}"
            )
    total = values.get("total")
    if total is not None and total <= 0:
        issues.append(f"合计为零或为负（{total:.2f}），需人工确认是否为红字发票")
    elif total is not None and any(v < 0 for v in values.values()):
        issues.append("存在负数金额但合计为正，需人工确认")
    return issues


def _pile(role: str, result: dict) -> str:
    """后端统一算分流结果，任何字段读不出来都不许崩。"""
    try:
        if not result.get("ok"):
            return "error"
        out = result.get("output")
        if not isinstance(out, dict):
            return "error"
        if role == "invoice":
            if _invoice_selfcheck(out):
                return "review"
            if _truthy(out.get("conflict")):
                return "review"
            if any(_blank(out.get(k)) for k in INVOICE_REQUIRED):
                return "review"
            return "auto"
        if role == "resume":
            decision = str(out.get("decision") or "").strip()
            # 顺序要紧：「不进面」含「进面」子串，必须先判明确决定。
            if any(k in decision for k in ("不进面", "淘汰", "不通过", "拒绝")):
                return "auto"
            if "待定" in decision or "不确定" in decision:
                return "review"
            if "进面" in decision:
                return "auto"
            return "review"
        if role == "ticket":
            return "auto" if float(out.get("confidence") or 0) >= 0.9 else "review"
        return "review"
    except Exception:  # noqa: BLE001
        return "review"


REGRADE_FIELDS = {
    "invoice": {"invoice_no", "issue_date", "seller", "buyer",
                "amount_excl_tax", "tax", "total", "items"},
    "resume": {"decision", "reason"},
    "ticket": {"category", "priority"},
}


def _regrade(
    role: str, eid: str, fields, operator, confirm: bool = False
) -> tuple[int, dict]:
    """人工改判：合并 output、重算 pile、记审计；主记录与审计同成同败。"""
    if role not in ROLES:
        return 400, {"ok": False, "error": f"未知岗位 {role}，可选 {', '.join(ROLES)}"}
    if not isinstance(fields, dict):
        return 400, {"ok": False, "error": "fields 必须是对象"}

    unknown = [k for k in fields if k not in REGRADE_FIELDS[role]]
    if unknown:
        return 400, {"ok": False, "error": f"不允许改写的字段：{', '.join(unknown)}"}

    operator = str(operator).strip() if operator is not None else ""
    operator = operator or "anonymous"

    with _HISTORY_LOCK:
        item = store.get_record(role, eid)
        if item is None:
            return 404, {"ok": False, "error": "记录不存在"}

        original_item = copy.deepcopy(item)
        before = item.get("output") if isinstance(item.get("output"), dict) else {}
        before = copy.deepcopy(before)
        merged = {**before, **fields}
        conflicts = _invoice_selfcheck(merged) if role == "invoice" else []
        expected_version = item.pop("version", None) or 1
        ts = datetime.now().isoformat(timespec="seconds")

        if "original_output" not in item:
            item["original_output"] = copy.deepcopy(before)
        item["output"] = merged
        item["updated_at"] = ts
        item["updated_by"] = operator
        item["pile"] = _pile(role, {"ok": True, "output": merged})
        item["conflicts"] = conflicts
        if confirm:
            item["confirmed_at"] = ts
            item["confirmed_by"] = operator

        item["expected_version"] = expected_version
        try:
            store.upsert_record(role, item)
        except store.VersionConflict as e:
            # 这次改判没有发生，不写审计；让调用方重新加载后再改。
            return 409, {
                "error": "版本已变，请重新加载后再改",
                "expected": e.expected,
                "actual": e.actual,
            }
        except Exception:  # noqa: BLE001
            return 500, {"ok": False, "stage": "persist", "error": "主记录写入失败"}
        item.pop("expected_version", None)
        row = store.get_record(role, eid)
        if row is None:
            return 500, {"ok": False, "stage": "persist", "error": "回读主记录失败"}
        version = row["version"]
        item = row

        line = {
            "ts": ts,
            "eid": eid,
            "role": role,
            "operator": operator,
            "action": "confirm" if confirm and not fields else "regrade",
            "version": version,
            "before": before,
            "after": merged,
            "changed_fields": list(fields),
        }
        try:
            store.append_audit(line)
        except Exception:  # noqa: BLE001
            try:
                store.upsert_record(role, original_item)
            except Exception:  # noqa: BLE001
                pass
            return 500, {
                "ok": False,
                "stage": "audit",
                "error": "审计写入失败，本次改判已回滚",
            }

        try:
            _purge_expired_unlocked()
        except Exception:  # noqa: BLE001
            pass

    return 200, {"ok": True, "item": item, "conflicts": conflicts}


def _audit_limit(value) -> int:
    """默认 50，上限 500；非整数或非正数一律回落 50。"""
    try:
        n = int(value)
    except (TypeError, ValueError):
        return 50
    if n < 1:
        return 50
    return min(n, 500)


@app.get("/api/audit")
def api_audit(request: Request = None, limit: str = "50"):
    ident, deny = _auth_gate(request, "GET")
    if deny:
        return deny
    if ident["role"] != "admin":
        return JSONResponse(
            status_code=403,
            content={"ok": False, "error": "当前身份无权查看审计"},
        )
    n = _audit_limit(limit)
    items = store.audit_events(n)
    total = len(store.audit_events(None))
    return {"ok": True, "items": items, "count": len(items), "total": total}


def _pricing() -> dict:
    """逐行解析 pricing.yaml 的 key: value；读不到按 0 计，不引入 yaml 库。"""
    rates = {"in_per_1m": 0.0, "out_per_1m": 0.0, "currency": "USD"}
    try:
        lines = PRICING_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return rates
    for line in lines:
        key, sep, value = line.partition(":")
        key = key.strip()
        if not sep or key not in rates:
            continue
        value = value.strip().strip('"')
        if key == "currency":
            rates[key] = value or "USD"
            continue
        try:
            rates[key] = float(value)
        except ValueError:
            continue
    return rates


def _usage_cost(prompt_tokens: int, completion_tokens: int, rates: dict) -> float:
    return round(
        prompt_tokens / 1e6 * rates["in_per_1m"]
        + completion_tokens / 1e6 * rates["out_per_1m"],
        6,
    )


@app.get("/api/usage")
def api_usage(request: Request = None, days: int = 7):
    """用量与成本汇总：仅 admin（AUTH=off 时 demo 身份即 admin）。"""
    ident, deny = _auth_gate(request, "GET")
    if deny:
        return deny
    if ident["role"] != "admin":
        return JSONResponse(
            status_code=403,
            content={"ok": False, "error": "当前身份无权查看用量"},
        )
    try:
        days = int(days)
    except (TypeError, ValueError):
        days = 7
    days = max(1, min(days, 90))
    summary = store.sum_usage(days)
    rates = _pricing()
    return {
        "ok": True,
        **summary,
        "days": days,
        "pricing": rates,
        "total_cost_usd": _usage_cost(
            summary["prompt_tokens"], summary["completion_tokens"], rates
        ),
    }


@app.get("/metrics")
def api_metrics():
    """Prometheus 抓取口。刻意为内网抓取不加鉴权：应在外层网关限制来源。"""
    return PlainTextResponse(
        metrics.render(), media_type="text/plain; version=0.0.4"
    )


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "service": "decide-kit-demo",
        "routes": ["ticket", "resume", "invoice"],
        "batch": True,
        "supported": sorted(ingest.SUPPORTED),
        "rateLimit": {"max": RATE_MAX, "windowSec": RATE_WINDOW},
        "auth": "on" if AUTH_ENABLED else "off",
        "auth_source": AUTH_SOURCE,
        "redact": "on" if REDACT_ENABLED else "off",
        "usage": "on",
        "metrics": "on",
        "circuit": {role: b.snapshot() for role, b in _BREAKERS.items()},
        "volumeEncryption": VOLUME_ENCRYPTION,
    }


def _ingest_and_run(
    role: str, name: str, data: bytes, jd: str | None = None,
    mime: str | None = None,
) -> tuple[int, dict]:
    """解析文件 → 调模型 → 判堆 → 落盘，返回 (HTTP 状态码, 响应体)。"""
    suffix = _safe_suffix(name)
    if suffix in _NO_EXTRACT_EXT:
        # shortcut: 图片/PDF 不接 OCR 与解析，只存原件并落一条需人工记录；
        # 接入 OCR 后改为抽取文本再走模型。
        text = ""
        kind = "pdf" if suffix == ".pdf" else "image"
        meta = {"no_extract": True}
        result = {"ok": True, "output": {}, "raw": "", "latency_ms": 0, "usage": None}
    else:
        try:
            text, kind, meta = ingest.extract(name, data)
        except Exception as e:  # noqa: BLE001
            return 400, {"ok": False, "stage": "ingest", "name": name, "error": str(e)}

        if role == "ticket":
            result = handle_ticket(text)
        elif role == "resume":
            result = handle_resume(text, jd)
        else:
            result = handle_invoice(text)

        if result.get("stage") == "breaker":
            return 503, result

    doc = _save_doc(name, data, mime)
    safe, redactions = _redact(role, text)

    ok = bool(result.get("ok"))
    body = {
        **doc,
        "ok": ok,
        "stage": "done" if ok else "model",
        "name": name,
        "kind": kind,
        "meta": meta,
        "chars": len(text),
        "pile": _pile(role, result),
        "conflicts": (
            _invoice_selfcheck(result.get("output"))
            if role == "invoice" and isinstance(result.get("output"), dict)
            else []
        ),
        "latency_ms": result.get("latency_ms", 0),
        "raw": result.get("raw", ""),
        "usage": result.get("usage"),
        "redactions": redactions,
        "text": safe[:6000],
        "text_redacted": safe != text,
    }
    if meta.get("no_extract"):
        body["note"] = "已保存原件；本界面不做 OCR/PDF 解析，字段需人工查看原件核对"
    if ok:
        body["output"] = result.get("output")
        new_id = _history_append(role, body, safe)
        if new_id is None:
            return 500, {
                "ok": False,
                "stage": "persist",
                "error": "历史写入失败，本条未保存，请重试",
            }
        body["id"] = new_id
    else:
        body["error"] = result.get("error")
    return 200, body


def _too_large() -> JSONResponse:
    return JSONResponse(
        status_code=413,
        content={
            "ok": False,
            "stage": "size",
            "error": "单文件超过 5 MB 上限，请拆分后再导入",
        },
    )


@app.post("/api/run/{role}")
def api_run(
    role: str,
    file: UploadFile = File(...),
    jd: str | None = Form(None),
    request: Request = None,
):
    # 先看头部再解析：超限请求不应被完整接收、落临时文件后才拒绝。
    if request is not None:
        declared = request.headers.get("content-length")
        try:
            if declared is not None and int(declared) > MAX_UPLOAD + 65536:
                return _too_large()
        except (TypeError, ValueError):
            pass
    _, deny = _auth_gate(request, "POST")
    if deny:
        return deny
    ok, wait = _rate_take()
    if not ok:
        return JSONResponse(
            status_code=429,
            headers={"Retry-After": str(wait)},
            content=_rate_error(wait),
        )
    if role not in ROLES:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": f"未知岗位 {role}，可选 {', '.join(ROLES)}"},
        )
    if role == "resume" and not (jd or "").strip():
        return JSONResponse(
            status_code=400,
            content={
                "ok": False,
                "stage": "jd",
                "error": "缺少岗位说明（JD）：请在表单里随简历一起提供目标岗位的 JD",
            },
        )
    name = file.filename or ""
    size = getattr(file, "size", None)
    if size is not None and size > MAX_UPLOAD:
        return _too_large()
    if size is None:
        data = file.file.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            return _too_large()
    else:
        data = file.file.read()
    status, body = _ingest_and_run(
        role, name, data, jd, getattr(file, "content_type", None)
    )
    headers = {}
    if status == 503 and body.get("stage") == "breaker":
        headers["Retry-After"] = str(body.get("retry_after", 1))
    return JSONResponse(status_code=status, content=body, headers=headers)


@app.get("/api/history/{role}")
def api_history(role: str, request: Request = None):
    _, deny = _auth_gate(request, "GET")
    if deny:
        return deny
    if role not in ROLES and role != "all":
        return _history_role_error(role)
    # 只读流量也要过留存期；扫库本身按分钟节流。
    _purge_throttled()
    if role == "all":
        return {"ok": True, "groups": {
            r: _history_sorted(store.list_records(r), r) for r in ROLES
        }}
    return {"ok": True, "items": _history_sorted(store.list_records(role), role)}


@app.get("/api/doc/{role}/{eid}")
def api_doc(role: str, eid: str, request: Request = None):
    """取回复核用原件；每次成功读取写一条 doc_view 审计。"""
    ident, deny = _auth_gate(request, "GET")
    if deny:
        return deny
    if role not in ROLES:
        return _history_role_error(role)
    item = store.get_record(role, eid)
    if item is None:
        return JSONResponse(
            status_code=404, content={"ok": False, "error": "记录不存在"}
        )
    sha = str(item.get("doc_sha") or "")
    path = _doc_path(sha, item.get("doc_name") or "") if _SHA_RE.fullmatch(sha) else None
    if path is None or not path.is_file():
        return JSONResponse(
            status_code=404,
            content={"ok": False, "error": "原件未保存（该记录导入于功能上线前）"},
        )
    _audit_append({
        "ts": datetime.now().isoformat(timespec="seconds"),
        "action": "doc_view",
        "role": role,
        "eid": eid,
        "operator": ident["name"],
        "doc_sha": sha,
    })
    return FileResponse(
        path,
        media_type=_doc_mime(item.get("doc_name") or "", item.get("doc_mime")),
        headers={"Content-Disposition": "inline"},
    )


PREVIEW_MAX_CHARS = 200000   # 在线预览单次最多返回的字符数
_PREVIEW_TEXT_EXT = {
    ".md", ".markdown", ".txt", ".csv", ".tsv", ".json", ".log", ".docx", ".xlsx",
}
_PREVIEW_IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}


@app.get("/api/doc/{role}/{eid}/view")
def api_doc_view(role: str, eid: str, request: Request = None):
    """把原件转成可直接显示的形态；每次成功读取写一条 doc_view 审计。"""
    ident, deny = _auth_gate(request, "GET")
    if deny:
        return deny
    if role not in ROLES:
        return _history_role_error(role)
    item = store.get_record(role, eid)
    if item is None:
        return JSONResponse(
            status_code=404, content={"ok": False, "error": "记录不存在"}
        )
    name = str(item.get("doc_name") or "")
    body = {
        "ok": True,
        "kind": "none",
        "text": "",
        "truncated": False,
        "note": "",
        "name": name,
        "bytes": int(item.get("doc_bytes") or 0),
    }
    sha = str(item.get("doc_sha") or "")
    path = _doc_path(sha, name) if _SHA_RE.fullmatch(sha) else None
    if path is None or not path.is_file():
        body["note"] = "该记录导入于功能上线前，未保存原件"
        return body

    suffix = path.suffix.lower()
    if suffix == ".pdf":
        body["kind"] = "pdf"
    elif suffix in _PREVIEW_IMAGE_EXT:
        body["kind"] = "image"
    elif suffix in _PREVIEW_TEXT_EXT:
        try:
            text = ingest.preview_text(path.name, path.read_bytes())
        except (OSError, ValueError) as e:
            return JSONResponse(
                status_code=500,
                content={"ok": False, "error": f"原件读取失败：{e}"},
            )
        if len(text) > PREVIEW_MAX_CHARS:
            text = text[:PREVIEW_MAX_CHARS]
            body["truncated"] = True
        body["kind"] = "text"
        body["text"] = text
        if suffix in (".docx", ".xlsx"):
            body["note"] = "这是解析后的文本，格式不保留"
        if body["truncated"]:
            body["note"] = (body["note"] + "；" if body["note"] else "") + "内容过长，已截断"
    else:
        body["note"] = "该格式不支持在线预览，请下载原件"

    _audit_append({
        "ts": datetime.now().isoformat(timespec="seconds"),
        "action": "doc_view",
        "role": role,
        "eid": eid,
        "operator": ident["name"],
        "doc_sha": sha,
        "via": "view",
    })
    return body


@app.delete("/api/history/{role}")
def api_history_clear(role: str, request: Request = None):
    ident, deny = _auth_gate(request, "DELETE")
    if deny:
        return deny
    if role not in ROLES and role != "all":
        return _history_role_error(role)
    targets = ROLES if role == "all" else (role,)
    with _HISTORY_LOCK:
        before_docs = _doc_refs()
        removed = sum(store.delete_all(t) for t in targets)
        _drop_unreferenced_docs(before_docs)
    audited = _audit_append({
        "ts": datetime.now().isoformat(timespec="seconds"),
        "action": "delete_all",
        "role": role,
        "operator": ident["name"],
        "removed": removed,
    })
    body = {"ok": True, "removed": removed}
    if not audited:
        body["audit"] = False
    return body


@app.delete("/api/history/{role}/{eid}")
def api_history_delete_one(role: str, eid: str, request: Request = None):
    ident, deny = _auth_gate(request, "DELETE")
    if deny:
        return deny
    if role not in ROLES:
        return _history_role_error(role)
    with _HISTORY_LOCK:
        item = store.get_record(role, eid)
        removed = 1 if store.delete_one(role, eid) else 0
        if removed:
            _cleanup_doc(item.get("doc_sha") if item else "")
    if not removed:
        return JSONResponse(status_code=404, content={"ok": False, "error": "记录不存在"})
    audited = _audit_append({
        "ts": datetime.now().isoformat(timespec="seconds"),
        "action": "delete_one",
        "role": role,
        "eid": eid,
        "operator": ident["name"],
    })
    body = {"ok": True, "removed": removed}
    if not audited:
        body["audit"] = False
    return body


@app.patch("/api/history/{role}/{eid}")
def api_history_regrade(
    role: str, eid: str, req: RegradeReq, request: Request = None
):
    ident, deny = _auth_gate(request, "PATCH")
    if deny:
        return deny
    status, body = _regrade(role, eid, req.fields, ident["name"], req.confirm)
    return JSONResponse(status_code=status, content=body)


def _run_text(
    role: str, req: TextReq | ResumeReq, now: float | None = None
) -> tuple[int, dict, dict]:
    """旧文本入口的限流 + 业务，可直接调用；返回 (状态码, 响应体, 响应头)。"""
    ok, wait = _rate_take(now)
    if not ok:
        return 429, _rate_error(wait), {"Retry-After": str(wait)}
    if role == "ticket":
        r = handle_ticket(req.text)
    elif role == "resume":
        r = handle_resume(req.text, req.jd)
    else:
        r = handle_invoice(req.text)
    if r.get("stage") == "breaker":
        return 503, r, {"Retry-After": str(r.get("retry_after", 1))}
    # 与 /api/run/{role} 同一套分流与金额自洽校验，避免同内容两处结论不一。
    body = dict(r)
    body["pile"] = _pile(role, r)
    out = r.get("output")
    body["conflicts"] = (
        _invoice_selfcheck(out)
        if role == "invoice" and isinstance(out, dict)
        else []
    )
    return (200, body, {}) if r["ok"] else (502, body, {})


@app.post("/api/ticket")
def api_ticket(req: TextReq, request: Request = None):
    _, deny = _auth_gate(request, "POST")
    if deny:
        return deny
    status, body, headers = _run_text("ticket", req)
    return JSONResponse(status_code=status, content=body, headers=headers)


@app.post("/api/resume")
def api_resume(req: ResumeReq, request: Request = None):
    _, deny = _auth_gate(request, "POST")
    if deny:
        return deny
    status, body, headers = _run_text("resume", req)
    return JSONResponse(status_code=status, content=body, headers=headers)


@app.post("/api/invoice")
def api_invoice(req: TextReq, request: Request = None):
    _, deny = _auth_gate(request, "POST")
    if deny:
        return deny
    status, body, headers = _run_text("invoice", req)
    return JSONResponse(status_code=status, content=body, headers=headers)


@app.get("/")
def index():
    return FileResponse(
        ROOT / "demo" / "index.html",
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "no-store, must-revalidate", "Pragma": "no-cache"},
    )
