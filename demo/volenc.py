"""数据目录所在卷是否静态加密（BitLocker / LUKS）的检测。

纯标准库，只读检测，不做任何写操作。任何失败都收敛成 status="unknown"，
绝不把异常抛给调用方。
"""
import os
import re
import subprocess
import sys

_NEED_ADMIN = "需要管理员权限核查 BitLocker（Get-BitLockerVolume 需提权运行）"
_NO_MODULE = "本机没有 BitLocker PowerShell 模块"


def _result(status: str, method: str, detail: str) -> dict:
    return {"status": status, "method": method, "detail": detail}


def _classify_failure(out: str) -> str:
    """把 PowerShell 原始错误收敛成一句可操作的话（不含堆栈、换行）。"""
    low = out.lower()
    if "拒绝访问" in out or "0x80070005" in low or "permissiondenied" in low or "cimexception" in low:
        return _NEED_ADMIN
    if "not recognized" in low or "commandnotfound" in low:
        return _NO_MODULE
    return f"无法识别的 BitLocker 输出（前 80 字符：{' '.join(out.split())[:80]}）"


def _windows(path: str) -> dict:
    drive = os.path.splitdrive(os.path.abspath(path))[0]
    if not drive:
        return _result("unknown", "bitlocker", "无法确定数据目录所在盘符")
    try:
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"(Get-BitLockerVolume -MountPoint '{drive}').VolumeStatus",
            ],
            capture_output=True,
            timeout=10,
        )
    except subprocess.TimeoutExpired:
        return _result("unknown", "bitlocker", "无法执行 BitLocker 查询（TimeoutExpired）")
    except Exception as e:  # noqa: BLE001
        return _result("unknown", "bitlocker", f"无法执行 BitLocker 查询（{type(e).__name__}）")
    # PowerShell 的错误文本跟随系统代码页（中文 Windows 为 GBK），
    # 状态枚举仍是 ASCII；按 UTF-8 宽松解码，保证 ASCII 关键字可用且不崩。
    def decode(b):
        raw = b or b""
        for enc in ("utf-8", "gbk"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                pass
        return raw.decode("utf-8", errors="replace")

    out = f"{decode(proc.stdout)}\n{decode(proc.stderr)}".strip()
    if proc.returncode != 0:
        return _result("unknown", "bitlocker", _classify_failure(out))
    if "FullyEncrypted" in out or "EncryptionInProgress" in out:
        return _result("encrypted", "bitlocker", out)
    if "FullyDecrypted" in out:
        return _result("plain", "bitlocker", out)
    return _result("unknown", "bitlocker", _classify_failure(out))


def _mount_unescape(value: str) -> str:
    """还原 /proc/mounts 的八进制转义（如空格写作 \\040）。"""
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), value)


def _dm_uuid(device: str) -> str | None:
    """/dev/mapper/x 或 /dev/dm-N → dm uuid 文本；读不到返回 None。"""
    name = os.path.basename(device)
    path = f"/sys/block/{name}/dm/uuid"
    if not os.path.exists(path):
        # /dev/mapper/x 通常是 /dev/dm-N 的软链，真实 uuid 挂在 dm-N 下。
        name = os.path.basename(os.path.realpath(device))
        path = f"/sys/block/{name}/dm/uuid"
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return None


_BLOCK_DEVICE_RE = re.compile(r"/dev/(sd|nvme|vd|xvd|hd|mmcblk)")


def _linux(path: str) -> dict:
    target = os.path.abspath(path)
    best_mp = None
    best_dev = None
    try:
        with open("/proc/mounts", encoding="utf-8", errors="replace") as f:
            for line in f:
                parts = line.split()
                if len(parts) < 2:
                    continue
                dev, mp = parts[0], _mount_unescape(parts[1])
                if target == mp or target.startswith(mp.rstrip("/") + "/"):
                    if best_mp is None or len(mp) > len(best_mp):
                        best_mp, best_dev = mp, dev
    except OSError as e:
        return _result("unknown", "luks", f"读取 /proc/mounts 失败：{e}")
    if best_mp is None:
        return _result("unknown", "luks", f"未找到 {target} 的挂载点")

    if best_dev.startswith("/dev/mapper/") or best_dev.startswith("/dev/dm-"):
        uuid = _dm_uuid(best_dev)
        if uuid is None:
            return _result("unknown", "luks", f"读不到 {best_dev} 的 dm uuid")
        if uuid.startswith("CRYPT-"):
            return _result("encrypted", "luks", f"{best_dev} ({best_mp}) dm uuid={uuid}")
        return _result("plain", "luks", f"{best_dev} ({best_mp}) 非 dm-crypt：{uuid}")
    if _BLOCK_DEVICE_RE.match(best_dev):
        return _result("plain", "luks", f"{best_dev} ({best_mp}) 普通块设备")
    return _result("unknown", "luks", f"无法识别设备 {best_dev}（挂载点 {best_mp}）")


def check(path: str) -> dict:
    """检测 path 所在卷：encrypted / plain / unknown。永不抛异常。"""
    try:
        if sys.platform.startswith("win"):
            return _windows(path)
        if sys.platform.startswith("linux"):
            return _linux(path)
        return _result("unknown", "unsupported", f"平台 {sys.platform} 不支持卷加密检测")
    except Exception as e:  # noqa: BLE001
        return _result("unknown", "unknown", f"{type(e).__name__}: {e}")
