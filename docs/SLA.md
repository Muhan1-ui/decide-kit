# 服务等级与验收
## 适用范围
单实例：一进程+PG 或 SQLite；多主机/副本/故障转移未实现。见 `docs/OPS.md`。
## 承诺
| 承诺 | 验法（`demo_check.py`） |
|---|---|
| 无令牌 401，viewer 越权 403 | 第 3、4 项 |
| 上传>5 MB → 413，不调模型 | 第 5 项（<200 ms） |
| 限流 30 次/分，超 429 + `Retry-After` | 第 6 项 |
| Prometheus 抓取指标 | `/metrics`；第 2 项 |
| 未加密卷拒绝启动（门禁） | 第 7 项 |
| 改判冲突 409 不写审计 | `tests_unit`：`OptimisticLockPgTest`、`RegradeConflictsPersistTest` |
| PG/SQLite 同测 | CI 两 job 通过 |
## 不承诺
- 可用性：不承诺百分比，单实例挂即不可用。
- 准确率：评测给出（promptfoo 2,400 case-run），非 SLA。
- 上游不可用即熔断（5 次失败/60 秒），503 属预期。
- 出口带宽/内网质量。
## 数据安全
- 留存 90 天（`DECIDEKIT_RETENTION_DAYS`）；到期删除并写 `purge` 审计，审计不删。
- 送模前脱敏身份证/手机号/邮箱/账号/纳税人识别号/姓名，不留原文。
- 审计单源（`audit` 表），可经 `scripts/export_audit.py`/`/api/audit` 导出，不可改。
- 仅卷级加密（BitLocker/LUKS）+ 启动门禁，不防系统权限。
- 原始文件按需落盘到 `demo/data/uploads/`（内容寻址去重），用于复核凭证；`GET /api/doc` 每次成功读取写 `doc_view` 审计。
- 备份必须同时覆盖 `demo/data/uploads/`，否则恢复后原件缺失。
## 备份与恢复
- `scripts/drill_backup_restore.py` 实测（32KB、5 条、1 条）：备份≤7.6ms、恢复≤10.2ms，记录 5/5、审计 1/1 一致。
- 备份落加密卷，用 `sqlite3.Connection.backup()`/`pg_dump`；禁拷 WAL 态主库。
## 故障升级
- 熔断：`/api/health` 的 `circuit` 显示岗位；503 带 `Retry-After`。
- 数据异常：查 `/api/audit`（谁/何时/改什么），再查 `demo/data/logs/app.jsonl`。
- 回滚：`git checkout` 上一 tag/commit 后重启；建表 `IF NOT EXISTS`，不动数据。
- 响应时限见合同。
