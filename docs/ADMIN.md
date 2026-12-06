# 管理员手册（ADMIN）

面向业务管理员：建令牌、分配权限、留存与清理、脱敏口径、日常审计查询、常见故障。

## 建令牌与权限

```bash
python scripts/mint_token.py <name> <role>
# 例：
python scripts/mint_token.py alice viewer
python scripts/mint_token.py bob operator
python scripts/mint_token.py carol admin
```

- `<name>` 会写进审计的 `operator` 字段，请用真名或工号。
- `<role>` 三档：`viewer` / `operator` / `admin`。
- 令牌只在 stdout 打印一次，写入 `demo/data/tokens.json` 后不再回显；丢了就重新生成。

权限矩阵：

| 能力 | 接口 | viewer | operator | admin |
|---|---|---|---|---|
| 查看记录/历史、健康检查 | `GET /api/history/*`、`GET /api/health` | ✅ | ✅ | ✅ |
| 跑批、导入、单条处理 | `POST /api/run/*`、`POST /api/*` | ❌ | ✅ | ✅ |
| 改判、确认 | `PATCH /api/history/*` | ❌ | ✅ | ✅ |
| 删除单条/整组记录 | `DELETE /api/history/*` | ❌ | ❌ | ✅ |
| 查看审计（谁改了什么） | `GET /api/audit` | ❌ | ❌ | ✅ |
| 查看调用量与成本 | `GET /api/usage` | ❌ | ❌ | ✅ |

补充：

- `GET /api/health` 无需令牌；其余接口都需要 `Authorization: Bearer <token>`。
- 审计与用量是“管理员专属”，即使 operator 的方法权限里有 GET 也会返回 403。
- 令牌文件每次鉴权都会重新读取，**增删令牌无需重启**；但 `DECIDEKIT_AUTH` 开关只在启动时读取，改开关要重启。

## 令牌文件位置与权限

- 路径：`demo/data/tokens.json`（可用 `--file` 指定其它路径，但服务仍读默认路径）。
- 结构：`{"<token>": {"name": "...", "role": "viewer|operator|admin"}}`；损坏或顶层不是对象时按空表处理（等于全部 401）。
- 权限要求：仅服务账号可读，建议：

```bash
chmod 600 demo/data/tokens.json
chmod 700 demo/data
```

Windows：

```powershell
icacls demo\data\tokens.json /inheritance:r /grant:r "$env:USERNAME:(R,W)"
```

- 不要把 `tokens.json` 提交到 Git；备份时与主库分开存放。

## 留存与清理

- `DECIDEKIT_RETENTION_DAYS`，默认 **90 天**，改完需重启。
- 判定口径：按**最后活动时间**，即 `max(created_at, updated_at)`；更新过（改判/确认）的记录会重新计时。
- 触发时机：服务启动时清理一次；之后在有读流量时按 60 秒节流补扫。没有流量就不会持续清理。
- 清理本身写审计：`action=purge`，detail 里带 `removed`（删除条数）与 `retention_days`。
- 限流计数库 `rate.db` 不参与留存，可随时删除重建。

## 脱敏口径

`DECIDEKIT_REDACT` 默认 **on**；设为 `off` 才关闭。脱敏发生在送模之前，模型看不到原文。

会被打码的类别（替换为方括号占位符）：

| 类别 | 占位符 | 适用岗位 |
|---|---|---|
| 身份证号（18 位） | `[身份证]` | 全部 |
| 手机号（11 位） | `[手机号]` | 全部 |
| 邮箱 | `[邮箱]` | 全部 |
| 银行账号（16–19 位） | `[账号]` | 全部 |
| 纳税人识别号（15/18/20 位字母数字混合） | `[纳税人识别号]` | 发票 |
| 姓名 | `[姓名]` | 工单、简历 |

姓名识别的边界：简历只在前 200 字内识别首行姓名与“姓名：张三”形式；工单/简历识别“客户/联系人/姓名：”以及“客户张三来电”这类位置+动词上下文。识别不了的不打码（宁可漏也不误伤正文）。

**明确不打码**：金额（不含税、税额、合计）、发票号、学历、工作年限、岗位/JD、日期、公司名等业务目标字段——打了这些任务就做不成。

取舍：**单向打码、不回填**。打掉的都不是模型要输出的业务字段，所以不需要也无法还原；落盘只存**脱敏后**文本（`records.payload.text`，最多 2000 字）；抽取出的正文在落库前脱敏，`records.payload.text` 只存脱敏后文本；**原始文件按需落盘**到 `demo/data/uploads/`（内容寻址、去重），用于复核时查看真实凭证，受留存期与加密卷门禁覆盖，读取会写 `doc_view` 审计；PDF 原件在抽屉内用浏览器内嵌阅读器显示。该保证由 `_history_append` 在写入前强制执行，不依赖调用方传参。业务字段（金额、发票号、日期、公司名、学历等）不打码，因此抽屉里仍能复核业务内容，只是姓名/证件号/手机号/邮箱/账号显示为 `[手机号]` 之类占位。

## 日常查询

```bash
export TOKEN=<admin 令牌>

# 最近 50 条审计：谁、在什么时候、改了什么
curl -s -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:8317/api/audit?limit=50"

# 最近 7 天调用量与成本
curl -s -H "Authorization: Bearer $TOKEN" \
  "http://127.0.0.1:8317/api/usage?days=7"
```

- `/api/audit`：`limit` 默认 50、上限 500；返回 `items`（含 `seq/ts/action/eid/role/operator/detail`）、`count`、`total`。
- `/api/usage`：`days` 范围 1–90，默认 7；返回调用次数、prompt/completion token、`by_role`、`by_day`、`total_cost_usd` 与当前 `pricing`。

## 常见故障

1. **所有请求 401**：`DECIDEKIT_AUTH=on` 但没有 `demo/data/tokens.json`、文件损坏、或令牌已被删除。先看 `/api/health` 的 `auth`，再用 `python scripts/mint_token.py <name> admin` 重新发一个；改令牌文件无需重启。
2. **429 Too Many Requests**：默认 60 秒内最多 30 次，按共享的 `rate.db` 计数。响应头 `Retry-After` 是到下一窗口的剩余秒数，按它退避即可；不要盲目重试。
3. **`/api/health` 显示 `auth_source=none`**：既没显式设 `DECIDEKIT_AUTH`，也没找到令牌文件，服务处于开放模式。生产环境必须补上令牌文件（或设 `DECIDEKIT_AUTH=on`）后重启。
