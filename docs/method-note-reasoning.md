# 方法记：统一 reasoning 口径（D14）

- 日期：2026-11-28
- 范围：所有调用模型的 route provider（`routes/*.py`，不含 `kb_gold.py` 与纯本地 `ticket_b.py`）
- 结论：统一改为**顶层** `reasoning_effort: "none"`，删除嵌套 `reasoning: {"effort": "none"}`。

## 1. 探测数据（网关实测）

对网关 `http://127.0.0.1:3425/v1/chat/completions` 发最小请求，同一句问题只改请求体：

| 字段写法 | 返回 `reasoning_tokens` |
|---|---:|
| 只有嵌套 `"reasoning": {"effort": "none"}` | 271 |
| 嵌套 + 顶层 `"reasoning_effort": "none"` | **0** |
| 都不写 | 380 |

结论：本网关**只认顶层 `reasoning_effort`**，嵌套写法不生效，等于思考仍然开着。此前仓库里多数 provider 只写了嵌套字段，因此它们在基线采集时实际上都在“思考开着”的状态下运行。

## 2. 本次改动

### 2.1 请求体构造（唯一实质改动）

11 个自建请求体的位置，全部把 `"reasoning": {"effort": "none"}` 换成顶层 `"reasoning_effort": "none"`；`meeting_b.py` 原本两种都写，删掉嵌套、只留顶层。

| 文件 | 改法 |
|---|---|
| `routes/contract_a.py` | 嵌套 → 顶层 |
| `routes/contract_b2.py`（`chat_big`） | 嵌套 → 顶层 |
| `routes/invoice_a.py` | 嵌套 → 顶层 |
| `routes/kb_a.py` | 嵌套 → 顶层 |
| `routes/meeting_a.py` | 嵌套 → 顶层 |
| `routes/resume_a.py` | 嵌套 → 顶层 |
| `routes/sheet_a.py` | 嵌套 → 顶层 |
| `routes/ticket_a.py` | 嵌套 → 顶层 |
| `routes/weekly_a.py` | 嵌套 → 顶层 |
| `routes/weekly_b.py` | 嵌套 → 顶层 |
| `routes/meeting_b.py` | 删嵌套，保留顶层（原为两种并存） |

以下 route 模块**没有自建请求体**，它们 `from <x>_a import chat` 复用上表的 `chat()`，因此改完上表后它们的请求自动带上顶层字段：`contract_a2.py`、`contract_b.py`、`invoice_b.py`、`kb_b.py`、`resume_b.py`、`sheet_b.py`。

未动：
- `routes/kb_gold.py`：不调用模型。
- `routes/ticket_b.py`：纯本地 BM25 kNN，全程不调用模型（文件自述），不存在请求体。

### 2.2 文档字符串同步

`invoice_a.py`、`kb_a.py`、`resume_a.py`、`ticket_a.py` 顶部 docstring 与 `meeting_b.py` 的 `chat()` docstring 曾写 `reasoning.effort=none` / 描述旧的不对称；同步改为“顶层 reasoning_effort=none”，避免代码与注释两处口径打架。**提示词、输出契约、重试次数、超时、max_tokens 均未改**。

### 2.3 校验

- 全部 19 个 `routes/*.py` 通过 `python -m py_compile`。
- 冒烟（真实请求，取 `usage.completion_tokens_details.reasoning_tokens`）：

| 文件 | reasoning_tokens |
|---|---:|
| `contract_a.py` | 0 |
| `kb_b.py`（复用 `kb_a.chat`） | 0 |
| `meeting_a.py` | 0 |
| `meeting_b.py` | 0 |

四个均为 0，确认顶层字段在真实调用链上生效。

## 3. 口径变化的如实说明

- 其余已完成的场景基线（合同、表格、知识库、工单、发票、周报、简历）是在“**两条路线都思考开着**”的条件下采集的：那时嵌套字段不生效，a / b 两条路线同条件，所以 A/B 之间的**相对结论仍然可比**。
- 但本次改动之后，这些基线**无法逐字节复现**：同样的样本、同样的 temperature 0，重跑会得到另一组数字，因为 provider 的思考状态从“开”变成了“关”。若之后要重跑任何一个已完成场景，应视为一次新的口径，不能与旧基线混在同一张表里直接比较绝对分。
- 会议场景的 A/B 对照（D13 起）本身已经暴露了这一点：D13 里 route-a 用嵌套字段（思考开）、route-b 用顶层字段（思考关），两组数字不是同条件。D14 起两边都关，才是这个维度的同条件对照。

## 4. 为什么选“统一关”而不是“统一开”

1. **省 token**：D13 的独立回放里，route-a 在思考开着时 30 条样本烧掉 52,115 个 reasoning token，占其 completion 的 86%；关掉后 completion 从 60,455 降到 8,671。
2. **快**：同一回放，route-a 单 case 平均延迟从 11.2 s 降到 3.0 s。
3. **与既有协议一致**：`docs/eval-protocol.md` 第 4 条本来就要求 provider 关闭思考（“思考内容会混进 content”）。顶上字段只是把这条要求真正落实。
4. **避免截断**：思考 token 会挤占 `max_tokens=8000`，长输出场景（如两段式第一段）会被 `finish_reason=length` 截断。

## 5. 遗留

- `docs/eval-protocol.md` 第 4 条的校验命令写的是 `grep -n 'reasoning' routes/*.py` 能看到 `"effort": "none"`。改动后字段名变为 `reasoning_effort`，该 grep 期望值已过时；协议文件本次未改，仅在此记一笔，供后续修订。
