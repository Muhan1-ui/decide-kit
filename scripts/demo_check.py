#!/usr/bin/env python3
"""现场演示：自起服务、7 项安全检查、自己退出。纯标准库，不碰模型。

    python scripts/demo_check.py            # 自起临时实例
    python scripts/demo_check.py --keep     # 保留临时目录
    python scripts/demo_check.py --base-url http://127.0.0.1:8021

所有数据（库、限流库、日志、临时令牌）都落在临时目录或原样还原，
结束后 demo/data/ 与运行前一致。
"""
import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOKENS_FILE = ROOT / "demo" / "data" / "tokens.json"
MINT = ROOT / "scripts" / "mint_token.py"
UPLOAD_PROBE_BYTES = 6 * 1024 * 1024
RATE_PROBES = 31
PORT_START = 8021
PORT_TRIES = 10
HEALTH_TIMEOUT = 20.0


# ---------------- HTTP ----------------
def http(base, method, path, headers=None, body=None, timeout=20):
    req = urllib.request.Request(
        base + path, data=body, method=method, headers=headers or {}
    )
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.headers, r.read(), time.perf_counter() - t0
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read(), time.perf_counter() - t0


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def multipart(filename, data):
    boundary = "----decidekit-check-9f3c1a"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode() + data + f"\r\n--{boundary}--\r\n".encode()
    return body, {"Content-Type": f"multipart/form-data; boundary={boundary}"}


def short(exc):
    """异常转成不带 traceback 的一行原因，最多 120 字符。"""
    return " ".join(str(exc).split())[:120]


# ---------------- 进程与端口 ----------------
def free_port():
    for port in range(PORT_START, PORT_START + PORT_TRIES):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
        return port
    raise RuntimeError(f"{PORT_START}..{PORT_START + PORT_TRIES - 1} 全部被占用")


def wait_health(base, proc, log_path):
    deadline = time.time() + HEALTH_TIMEOUT
    while time.time() < deadline:
        if proc.poll() is not None:
            return False, f"服务提前退出，退出码 {proc.returncode}"
        try:
            status, _, _, _ = http(base, "GET", "/api/health", timeout=1)
            if status == 200:
                return True, "ok"
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(0.25)
    return False, f"{HEALTH_TIMEOUT:.0f}s 内未就绪"


def stop(proc):
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


# ---------------- 令牌 ----------------
def mint(role, env):
    out = subprocess.run(
        [sys.executable, str(MINT), f"demo-{role}", role],
        cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=30,
    )
    if out.returncode != 0:
        raise RuntimeError(f"mint_token {role} 失败：{out.stderr.strip()[:300]}")
    return out.stdout.strip().splitlines()[-1]


def prepare_tokens(tmp, env):
    """返回 (tokens, 还原函数)。存在则备份，不存在则记下由自己创建。"""
    existed = TOKENS_FILE.exists()
    backup = tmp / "tokens.backup.json"
    if existed:
        shutil.copy2(TOKENS_FILE, backup)

    def restore():
        if existed:
            shutil.copy2(backup, TOKENS_FILE)
        elif TOKENS_FILE.exists():
            TOKENS_FILE.unlink()

    try:
        tokens = {role: mint(role, env) for role in ("admin", "operator", "viewer")}
    except Exception:
        restore()
        raise
    return tokens, restore


# ---------------- 七项检查 ----------------
def run_checks(base, tokens, env):
    results = []

    def report(name, ok, evidence):
        results.append(ok)
        print(f"{'PASS' if ok else 'FAIL'}   {name}   {evidence}")

    admin = bearer(tokens["admin"])
    viewer = bearer(tokens["viewer"])

    def c_health():
        # 1 健康检查字段
        status, _, raw, _ = http(base, "GET", "/api/health")
        try:
            body = json.loads(raw)
        except ValueError:
            body = {}
        ok = (
            status == 200
            and body.get("auth") == "on"
            and body.get("metrics") == "on"
            and isinstance(body.get("volumeEncryption"), dict)
        )
        ev = (
            f"status={status} auth={body.get('auth')} metrics={body.get('metrics')} "
            f"volumeEncryption={'对象' if isinstance(body.get('volumeEncryption'), dict) else '缺失'}"
        )
        return ok, ev

    def c_metrics():
        # 2 Prometheus 指标
        status, _, raw, _ = http(base, "GET", "/metrics")
        ok = status == 200 and b"# TYPE decidekit_" in raw
        return ok, f"status={status} 含 # TYPE decidekit_={ok}"

    def c_no_token():
        # 3 无令牌拒绝
        status, _, _, _ = http(base, "GET", "/api/history/invoice")
        return status == 401, f"status={status}"

    def c_viewer_audit():
        # 4 权限档位：viewer 不能看审计
        status, _, _, _ = http(base, "GET", "/api/audit", headers=viewer)
        return status == 403, f"viewer→/api/audit status={status}"

    def c_upload():
        # 5 上传上限：6 MB 在鉴权/模型之前被拒
        big, mp_headers = multipart("probe.bin", b"x" * UPLOAD_PROBE_BYTES)
        headers = {**admin, **mp_headers}
        status, _, _, cost = http(
            base, "POST", "/api/run/invoice", headers=headers, body=big
        )
        ok = status == 413 and cost < 3.0
        return ok, f"{UPLOAD_PROBE_BYTES // (1024 * 1024)}MB→status={status} 耗时={cost * 1000:.0f}ms"

    def c_rate():
        # 6 跨进程限流：未知岗位在限流之后、模型之前返回 400
        small, mp_headers = multipart("probe.txt", b"x")
        hit_at = None
        wait = ""
        for i in range(1, RATE_PROBES + 1):
            status, resp_headers, _, _ = http(
                base, "POST", "/api/run/probe",
                headers={**admin, **mp_headers}, body=small,
            )
            if status == 429:
                hit_at = i
                wait = resp_headers.get("Retry-After") or resp_headers.get("retry-after") or ""
                break
        ok = hit_at is not None and bool(wait)
        ev = (
            f"第 {hit_at} 次 429 retry-after={wait or '缺失'}" if hit_at
            else f"{RATE_PROBES} 次内未出现 429"
        )
        return ok, ev

    def c_volume():
        # 7 加密卷门禁：另起子进程，要求加密且不给 ACK → 退出码 2
        child_env = dict(env)
        child_env["DECIDEKIT_REQUIRE_ENCRYPTED_VOLUME"] = "1"
        child_env.pop("DECIDEKIT_ENCRYPTED_VOLUME_ACK", None)
        child_env["PYTHONIOENCODING"] = "utf-8"
        try:
            out = subprocess.run(
                [sys.executable, "-c", "import demo.server"],
                cwd=str(ROOT), env=child_env, capture_output=True, timeout=60,
            )
            text = (out.stdout + out.stderr).decode("utf-8", errors="replace")
            ok = out.returncode == 2 and "拒绝启动" in text
            return ok, f"退出码={out.returncode} 含拒绝启动={'拒绝启动' in text}"
        except subprocess.TimeoutExpired:
            return False, "子进程 60s 超时"

    checks = (
        ("健康检查字段", c_health),
        ("Prometheus 指标", c_metrics),
        ("无令牌拒绝", c_no_token),
        ("权限档位", c_viewer_audit),
        ("上传上限", c_upload),
        ("跨进程限流", c_rate),
        ("加密卷门禁", c_volume),
    )
    for name, fn in checks:
        try:
            ok, ev = fn()
        except Exception as e:
            ok, ev = False, f"{type(e).__name__}: {short(e)}"
        report(name, ok, ev)

    return results


# ---------------- 主流程 ----------------
def summarize(results):
    passed = sum(1 for r in results if r)
    total = len(results)
    print(f"{total} 项中通过 {passed} 项")
    if total and passed == total:
        print("结论: 全部通过")
    else:
        print(f"结论: 有 {total - passed} 项失败")
    return 0 if total == 7 and passed == 7 else 1


def main():
    parser = argparse.ArgumentParser(description="decide-kit 安全边界现场演示")
    parser.add_argument("--base-url", help="跳过自起服务，直接对已有实例跑")
    parser.add_argument("--keep", action="store_true", help="保留临时文件便于排查")
    args = parser.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="decidekit-demo-check-"))
    env = dict(os.environ)
    env.update({
        "DECIDEKIT_AUTH": "1",
        "DECIDEKIT_DB": str(tmp / "demo.db"),
        "DECIDEKIT_RATE_DB": str(tmp / "rate.db"),
        "DECIDEKIT_LOG_DIR": str(tmp / "logs"),
        "PYTHONIOENCODING": "utf-8",
    })

    proc = None
    server_log = tmp / "server.log"
    log_handle = None
    base = (args.base_url or "").rstrip("/")
    results = []
    keep = args.keep
    try:
        try:
            tokens, restore_tokens = prepare_tokens(tmp, env)
            try:
                started = True
                if not base:
                    port = free_port()
                    base = f"http://127.0.0.1:{port}"
                    log_handle = open(server_log, "wb")
                    proc = subprocess.Popen(
                        [sys.executable, "-m", "uvicorn", "demo.server:app",
                         "--host", "127.0.0.1", "--port", str(port)],
                        cwd=str(ROOT), env=env,
                        stdout=log_handle, stderr=subprocess.STDOUT,
                    )
                    ready, why = wait_health(base, proc, server_log)
                    if not ready:
                        started = False
                        results.append(False)
                        print(f"FAIL   启动   服务在 {HEALTH_TIMEOUT:.0f}s 内未响应（端口 {port}）")
                        log_handle.flush()
                        print(server_log.read_text(encoding="utf-8", errors="replace")[-2000:])
                if started:
                    results = run_checks(base, tokens, env)
            finally:
                if proc is not None:
                    stop(proc)
                    proc = None
                if log_handle is not None:
                    log_handle.close()
                restore_tokens()
        except Exception as e:
            results.append(False)
            print(f"FAIL   运行   未知错误: {type(e).__name__}: {short(e)}")
    finally:
        if keep:
            print(f"临时文件保留在 {tmp}")
        else:
            shutil.rmtree(tmp, ignore_errors=True)

    return summarize(results)


if __name__ == "__main__":
    sys.exit(main())
