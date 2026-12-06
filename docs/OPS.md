# 运维手册（OPS）

面向客户 IT / 运维同学：部署、配置、健康检查、数据位置、备份、恢复、升级回滚。
命令默认可在仓库根目录的 bash 中直接粘贴；Windows PowerShell 把 `export` 换成 `$env:NAME="value"` 即可。

## 部署

- Python：**3.12**（CI 固定 3.12）；最低 3.10（代码使用了 `str | None` 类型语法）。
- 依赖只有 `requirements.txt` 里四项，不需要数据库驱动（标准库 `sqlite3`）。

```bash
cd /path/to/decide-kit
python -m pip install -r requirements.txt

# 启动：监听 127.0.0.1:8317（本机演示默认）
python -m uvicorn demo.server:app --host 127.0.0.1 --port 8317
```

端口可用 `DECIDEKIT_PORT` 覆盖，默认 8317（8000 常被其它服务占用）。

生产建议：

- 只绑定内网/回环地址（如上面的 `127.0.0.1`），由 Nginx / 网关对外提供 TLS 与访问控制。
- **CORS 当前允许所有来源**（`allow_origins=["*"]`）。生产必须在网关层收紧到实际前端域名，并限制方法/请求头。
- 多进程/多 worker 可共用同一个 SQLite 文件（WAL + `BEGIN IMMEDIATE`）；限流也落在共享的 `rate.db` 上。
- 上传单文件上限 5MB，网关层可再设一层请求体上限。
- 支持的导入格式：`.txt` `.md` `.markdown` `.csv` `.tsv` `.json` `.log` `.docx` `.xlsx` `.pdf`；**扫描件 PDF 不支持**（无文本层），需先 OCR 或改用电子发票。

## 环境变量

| 变量 | 取值 | 默认 | 含义 | 改完要重启？ |
|---|---|---|---|---|
| `DECIDEKIT_AUTH` | `on` / `off` / 空 | 空 | 空：有 `demo/data/tokens.json` 就开启鉴权（`auth_source=tokens_file`），没有就关闭（`auth_source=none`）；`on` 强制开启；`off` 强制关闭 | 是 |
| `DECIDEKIT_RETENTION_DAYS` | 正整数（天） | `90` | 记录留存期，按最后活动时间清理；非整数启动会报错 | 是 |
| `DECIDEKIT_DB` | 文件路径 | `demo/data/decidekit.db` | SQLite 主库（记录 + 审计 + 用量） | 是 |
| `DECIDEKIT_RATE_DB` | 文件路径 | `demo/data/rate.db` | 限流计数库（每分钟窗口） | 是 |
| `DECIDEKIT_REDACT` | `on` / `off` | `on` | 送模前 PII 脱敏开关；除字面 `off` 外都按开启处理 | 是 |

示例：

```bash
export DECIDEKIT_AUTH=on
export DECIDEKIT_RETENTION_DAYS=90
export DECIDEKIT_DB=/srv/decidekit/data/decidekit.db
export DECIDEKIT_RATE_DB=/srv/decidekit/data/rate.db
export DECIDEKIT_REDACT=on
python -m uvicorn demo.server:app --host 127.0.0.1 --port 8000
```

## 网关凭据

`routes/` 里的路线脚本通过两个环境变量读取网关地址与密钥：

| 变量 | 默认 | 含义 |
|---|---|---|
| `DECIDEKIT_GATEWAY_URL` | `http://127.0.0.1:3425/v1/chat/completions` | 网关 chat completions 端点 |
| `DECIDEKIT_GATEWAY_KEY` | `magpie` | 网关 Bearer 令牌 |

默认值与历史行为一致（默认值写在代码里，仓库不含真实密钥）；不设环境变量时行为完全不变。

**已知未做**：`demo/data/tokens.json` 里存的是明文令牌（便于本地演示直接读取）。生产环境应改为存哈希（如 sha256）并在校验时比对哈希，或改用 OIDC——当前未实现，属已知缺口。

## 静态加密（数据落盘）

本系统只支持**卷级加密**：Windows 用 BitLocker，Linux 用 LUKS。不做应用层加密，也不对单个字段或文件加密。加密由操作系统在卷这一层完成，应用只检测、不参与密钥管理。

启用启动门禁：

```bash
export DECIDEKIT_REQUIRE_ENCRYPTED_VOLUME=1     # 1=启用门禁，其它值/不设为关闭
export DECIDEKIT_ENCRYPTED_VOLUME_ACK=1         # 1=运维已人工确认，显式承担风险
python -m uvicorn demo.server:app --host 127.0.0.1 --port 8000
```

门禁在进程启动时检查数据目录所在的卷（默认 `demo/data`）：

| 检测结果 | 含义 | 门禁启用时的处置 |
|---|---|---|
| `encrypted` | 卷已加密（BitLocker `FullyEncrypted`/`EncryptionInProgress`，或 LUKS `dm uuid=CRYPT-*`） | 正常启动 |
| `plain` | 确认卷未加密 | **拒绝启动**（退出码 2），提示改用加密卷或设置 ACK |
| `unknown` | 检测不到（常见：非管理员下 `Get-BitLockerVolume` 抛 COMException；容器 overlay 等无法识别的挂载） | **同样拒绝启动**（退出码 2），措辞是「无法确认」而非「未加密」，同样提示 ACK 出口 |

`DECIDEKIT_ENCRYPTED_VOLUME_ACK=1` 的含义是：运维人员已经人工核查并**显式承担**未加密/无法确认的风险。它只会让进程继续启动，并在日志里打一条 `WARNING`；`GET /api/health` 的 `volumeEncryption` 会如实返回 `required=true`、实际 `status`（`plain` 或 `unknown`，绝不伪造成 `encrypted`）和 `acked=true`。未启用门禁时 `required=false`，且不做检测，`status` 为 `unknown`、`detail` 说明「未检测」。

**能力边界**：卷级加密防的是物理介质丢失、磁盘被拆走或离线拷贝；它**不防**已经获得系统权限的进程、被攻陷的运维账号或在线运行时的数据读取。客户若要求「运维也看不到数据」，需要字段级加密 + 密钥托管（KMS/HSM），属另一量级的改造，当前未实现。

## 健康检查

`GET /api/health` 不需要令牌：

```bash
curl -s http://127.0.0.1:8317/api/health
```

| 字段 | 含义 |
|---|---|
| `ok` / `service` | 服务存活标记与名称 |
| `routes` | 已启用的三个业务路由：`ticket` / `resume` / `invoice` |
| `batch` | 是否支持批量导入 |
| `supported` | 可解析的文件扩展名清单 |
| `rateLimit.max` / `rateLimit.windowSec` | 限流阈值：`windowSec` 秒内最多 `max` 次（默认 60 秒 30 次） |
| `auth` | 鉴权总开关：`on` / `off` |
| `auth_source` | 开关来源：`env`（显式配置）/ `tokens_file`（检测到令牌文件）/ `none`（未配置，开放模式） |
| `redact` | PII 脱敏：`on` / `off` |
| `usage` | 用量计量：`on` |

判读要点：`auth=on` 且 `auth_source=tokens_file` 才算“文件即开启”；`auth_source=none` 表示当前没有任何鉴权，生产环境不允许。

## 数据与日志位置

| 内容 | 默认路径 | 说明 |
|---|---|---|
| 主库 | `demo/data/decidekit.db` | SQLite WAL 模式；运行时还会有同目录的 `decidekit.db-wal`、`decidekit.db-shm` |
| 限流库 | `demo/data/rate.db` | 可随时删除重建（只丢当前分钟计数） |
| 审计 | 主库内 `audit` 表 | 通过 `GET /api/audit`（admin）查看 |
| 用量 | 主库内 `usage` 表 | 通过 `GET /api/usage`（admin）查看 |
| 令牌 | `demo/data/tokens.json` | 见《管理员手册》，需单独备份与限权 |
| 模型旁路日志 | `%LOCALAPPDATA%\Temp\decide-kit-llm.jsonl` | Windows 下由各路由写入；记录模型、token 数、耗时等元数据，不含正文。非 Windows 未设置 `LOCALAPPDATA` 时不写 |

注意：主库是 WAL 模式，**不要只拷 `decidekit.db`**——最新事务可能还在 `-wal` 里。必须用下面的在线备份。

## 数据库：正式用 PostgreSQL，本地用 SQLite

- 正式形态：PostgreSQL 16，连接串通过环境变量 `DECIDEKIT_DB=postgresql://用户:口令@主机:端口/库名` 提供；
- 本地开发：不设该变量时回落 `demo/data/decidekit.db`（SQLite + WAL），**仅单机、不支持多主机并发写，不得用于生产**；
- 建库命令：`CREATE DATABASE decidekit;`（测试库 `decidekit_test`）；
- 版本并发：改判走乐观锁，`version` 由数据库自增（`records.version + 1`），条件 `WHERE records.version = <调用方读到的版本>`；冲突返回 **409**「版本已变，请重新加载后再改」，**不写审计**；
- 已知限制：连接管理用 `threading.local()`，单进程内每线程一条连接；多 worker 部署时连接数 = 进程数 × 线程数，需要时再换连接池。

## 备份

用 SQLite 在线备份 API（`sqlite3.Connection.backup()`），它会把 WAL 中尚未 checkpoint 的事务一并写入备份，且不阻塞线上读写：

```bash
mkdir -p backup
python - <<'PY'
import sqlite3, time
from pathlib import Path

src_path = "demo/data/decidekit.db"          # 与 DECIDEKIT_DB 一致
out = Path("backup") / f"decidekit-{time.strftime('%Y%m%d-%H%M%S')}.db"

src = sqlite3.connect(src_path)
dst = sqlite3.connect(out)
src.backup(dst)          # 在线备份，包含 WAL 内容
dst.close(); src.close()
print(out, out.stat().st_size, "bytes")
PY
```

也可以用 sqlite3 命令行：`sqlite3 demo/data/decidekit.db ".backup 'backup/decidekit-YYYYmmdd-HHMMSS.db'"`。

- 命名：`decidekit-YYYYmmdd-HHMMSS.db`（UTC 或统一时区，写进值班记录）。
- 保留策略建议：本机保留 14 份每日 + 8 份每周，至少一份异地/对象存储；每季度做一次恢复演练（见下）。
- 备份文件同时包含 `records`、`audit`、`usage` 三张表。
- `tokens.json` 不在库里，需单独备份并保持仅服务账号可读。
- 备份必须**同时**覆盖 `demo/data/uploads/`（否则恢复后原件缺失）。

## 恢复

1. 停服务（`Ctrl+C`，或结束 uvicorn 进程）。
2. 把备份文件放到 `DECIDEKIT_DB` 指向的位置；原库若存在，先改名留档（如 `decidekit.db.broken-YYYYmmdd`）。
3. **删除目标位置同名的 `-wal` / `-shm` 文件**，否则 SQLite 可能重放旧日志：
   ```bash
   rm -f demo/data/decidekit.db-wal demo/data/decidekit.db-shm
   ```
4. 启动服务：
   ```bash
   python -m uvicorn demo.server:app --host 127.0.0.1 --port 8000
   ```
5. 用 admin 令牌校验条数：
   ```bash
   export TOKEN=<admin 令牌>
   curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8317/api/audit?limit=1
   curl -s -H "Authorization: Bearer $TOKEN" "http://127.0.0.1:8317/api/usage?days=90"
   curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8317/api/history/all
   ```
   对比 `audit` 的 `total`、`usage` 的 `calls`、历史记录条数与备份前记录一致，再放流量。

## 升级与回滚

升级：

```bash
git pull
python -m pip install -r requirements.txt
# 重启服务
python -m unittest discover -s tests_unit -t .
```

回滚：

```bash
git checkout <上一个 tag 或 commit hash>
python -m pip install -r requirements.txt
# 重启服务
```

- **库结构变更前必须先备份**；本版本建表全部是 `CREATE TABLE IF NOT EXISTS`，回滚旧代码不会自动降级表结构。
- 回滚后若旧代码不认识新表/新列，以备份恢复为准，不要手工改表。

## 演练记录

2026-12-04 在本机 Windows 11 上实跑（临时目录，未触碰 `demo/data`）。复现命令：

```bash
python scripts/drill_backup_restore.py
```

脚本默认只在临时目录造 5 条记录 + 1 条审计，用在线 `backup()` 备份到 `bak.db`，再把备份当恢复目标打开校验；只有显式传 `--db` / `--out` 才在临时目录外操作，且目标已存在时拒绝执行。

| 日期 | 库大小 | 记录数 | 备份耗时 | 恢复耗时 | 校验结果 |
|---|---|---|---|---|---|
| 2026-12-04 | 32.0KB | 5 | 5.5ms | 7.9ms | 记录 5/5、审计 1/1 一致 |

校验明细：备份文件 32.0KB；备份 5.5ms；以备份为新库打开并查询 7.9ms；记录 5 条、审计 1 条，抽查 `drill-3` 的 `no=INV-003`、`total=300`、`role=invoice` 全部一致。

## 如何现场演示

```bash
python scripts/demo_check.py          # 自起临时实例，跑 7 项安全边界后自动清理
python scripts/demo_check.py --base-url http://127.0.0.1:8021   # 对已有实例跑
```

脚本只用标准库与真实 HTTP 请求，不调模型；发现失败退出码 1，全通过为 0。临时库、限流库、日志与令牌都在临时目录，结束后 `demo/data/` 保持原样；排查时加 `--keep` 保留现场。
