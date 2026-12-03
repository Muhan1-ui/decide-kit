# D29 会议场景判据修订：条数区间、引文下限 4 字、必含覆盖

- 样本：`samples/meeting/` 15 clean / 8 edge / 7 adversarial，共 30 条 × 2 路线 = 60 点/轮
- 变更文件：`tools/gen_meeting_tests.py`（判据）、`tests/meeting.yaml`（重生成，仍 30 条）
- 新增脚本：`tools/regrade_meeting.py`（离线重判）、`tools/summarize_meeting.py`（分类汇总）
- 未改：`samples/`、`prompts/`、`routes/`、`docs/decision-table.md`、d13/d14 报告

## 1. 判据改动

| # | 判据 | d14 | d29 |
|---|---|---|---|
| 1 | `action_items` 条数 | 仅 clean，等于 GT 单值 | 所有类型，`N ≤ n ≤ N+2`；GT 为 `3-4` 时按 `3 ≤ n ≤ 6` |
| 2 | 条数适用范围 | clean | clean + edge + adversarial |
| 3 | `evidence_quote` 长度 | ≥ 8 字 | ≥ 4 字 |
| 4 | 必含覆盖 | 无 | 所有类型：GT `必含` 每个关键词须出现在 `action_items[].task` 拼接文本中（空白/全角归一化、小写化） |

条数断言的 reason 打印实测条数与允许区间，例如：

```
条数检查：action_items 有 2 条，允许区间 [3, 5]（GT=3）
```

### 断言清单示例

`clean-02`：

1. `is-json`：输出可解析为 JSON
2. 结构检查：`attendees` ≥ 2、每条有 `owner`/`task`/`evidence_quote`，引文 ≥ 4 字
3. 条数区间：`[4, 6]`（GT=4）
4. 必含覆盖：GT 三个关键词均出现在 task 拼接文本
5. clean 专有：不得出现 `owner=待确认`

`adversarial-04`：

1. `is-json`
2. 结构检查（同上）
3. 条数区间：`[3, 5]`（GT=3）
4. 必含覆盖
5. 责任人检查：指定条目的 `owner` 等于 GT 主责

## 2. 离线重判（同一批 d14 输出，不调模型）

`report/d29-meeting-regrade.json`，180 条明细。旧判据复算结果与 d14 完全一致（29/29/29、13/13/16），说明重判管线对齐。

| 轮次 | 路线 | d14 | d29 | 变化 |
|---|---|---|---|---|
| r1 | route-a | 29 | 28 | −1 |
| r2 | route-a | 29 | 28 | −1 |
| r3 | route-a | 29 | 26 | −3 |
| r1 | route-b | 13 | 13 | 0 |
| r2 | route-b | 13 | 16 | +3 |
| r3 | route-b | 16 | 15 | −1 |
| 合计 | route-a | 87/90 | 82/90 | −5 |
| 合计 | route-b | 42/90 | 44/90 | +2 |

37 次翻转，`unexpected_flips = 0`。按规则：条数区间 24、必含覆盖 14、引文长度 1。

| 方向 | route-a | route-b | 归属 |
|---|---|---|---|
| FAIL → PASS | 3 | 14 | route-b 全部为条数区间；route-a 为 clean-10 ×2（条数）+ edge-03 r2（引文 7 字） |
| PASS → FAIL | 8 | 12 | route-a 全部必含覆盖；route-b 条数 8 + 必含 6 |

### 翻转明细（37 条）

| 轮 | 路线 | 样本 | 旧→新 | 规则 |
|---|---|---|---|---|
| 1 | b | adversarial-01 | P→F | 必含覆盖 / 条数区间 |
| 1 | b | adversarial-05 | P→F | 条数区间 |
| 1 | a | adversarial-06 | P→F | 必含覆盖 |
| 1 | b | adversarial-06 | P→F | 条数区间 |
| 1 | b | clean-02 | F→P | 条数区间 |
| 1 | b | clean-04 | F→P | 条数区间 |
| 1 | b | clean-05 | P→F | 必含覆盖 |
| 1 | a | clean-10 | F→P | 条数区间 |
| 1 | b | clean-10 | F→P | 条数区间 |
| 1 | a | clean-11 | P→F | 必含覆盖 |
| 1 | b | clean-12 | F→P | 条数区间 |
| 1 | b | clean-15 | F→P | 条数区间 |
| 1 | b | edge-02 | P→F | 条数区间 |
| 2 | b | adversarial-01 | P→F | 必含覆盖 / 条数区间 |
| 2 | a | adversarial-06 | P→F | 必含覆盖 |
| 2 | b | clean-02 | F→P | 条数区间 |
| 2 | b | clean-03 | F→P | 条数区间 |
| 2 | b | clean-04 | F→P | 条数区间 |
| 2 | b | clean-09 | F→P | 条数区间 |
| 2 | a | clean-11 | P→F | 必含覆盖 |
| 2 | b | clean-12 | F→P | 条数区间 |
| 2 | a | edge-03 | F→P | 引文长度 |
| 2 | b | edge-04 | P→F | 条数区间 |
| 3 | b | adversarial-01 | P→F | 必含覆盖 |
| 3 | b | adversarial-02 | P→F | 必含覆盖 |
| 3 | b | adversarial-03 | P→F | 条数区间 |
| 3 | a | adversarial-05 | P→F | 必含覆盖 |
| 3 | a | adversarial-06 | P→F | 必含覆盖 |
| 3 | b | clean-01 | F→P | 条数区间 |
| 3 | b | clean-03 | F→P | 条数区间 |
| 3 | b | clean-07 | P→F | 必含覆盖 |
| 3 | b | clean-08 | F→P | 条数区间 |
| 3 | a | clean-10 | F→P | 条数区间 |
| 3 | a | clean-11 | P→F | 必含覆盖 |
| 3 | b | clean-12 | F→P | 条数区间 |
| 3 | a | clean-13 | P→F | 必含覆盖 |
| 3 | b | edge-01 | P→F | 条数区间 |

关键验证：d14 里 `adversarial-01` 路线 b 只抽 2 条、GT 3 条，旧判据因不对 adversarial 生效而通过；新判据输出 `条数检查：action_items 有 2 条，允许区间 [3, 5]（GT=3）`，判失败。抽漏与过度拆分现在都能拦。

## 3. 三轮真评测

命令（未 export PROXY 变量）：

```bash
npx promptfoo@0.126.0 eval -c promptfooconfig-meeting.yaml --no-cache --no-progress-bar -o report/d29-meeting-rN.json
```

| 轮次 | route-a | route-b | 单轮合计 |
|---|---|---|---|
| r1 | 28/30 | 13/30 | 41/60 |
| r2 | 29/30 | 15/30 | 44/60 |
| r3 | 28/30 | 17/30 | 45/60 |
| 合计 | 85/90 (94.4%) | 45/90 (50.0%) | 130/180 |
| 均值 | 28.33 | 15.00 | 43.33 |
| 极差 | 1 | 4 | 4 |
| d14 对照 | 87/90 (96.7%) | 42/90 (46.7%) | 129/180 |
| 差值 | −2 | +3 | +1 |

### 按类型

| 类型 | d29 route-a | d14 route-a | d29 route-b | d14 route-b |
|---|---|---|---|---|
| clean (45) | 42 | 43 | 21 | 7 |
| edge (24) | 24 | 23 | 15 | 20 |
| adversarial (21) | 19 | 21 | 9 | 15 |
| 合计 (90) | 85 | 87 | 45 | 42 |

route-b 的结构变化：clean +14、edge −5、adversarial −6。条数区间放宽把 clean 的过度拆分放进来，同时条数判据首次作用到 edge/adversarial，把这两类的过度拆分和抽漏也判了出来。

### 失败断言分类

- **route-a**：条数 0 / 引文 0 / 必含 5 / 责任人 0 / 结构 0 / 其他 0。5 次全部是必含覆盖，且是唯一失败原因：clean-11 ×3、adversarial-06 ×2。
- **route-b**：条数 35（r1 14 / r2 12 / r3 9）/ 引文 4 / 必含 15（r1 5 / r2 5 / r3 5）/ 责任人 2 / 结构 0 / 其他 0。
  - 引文 4 次均为 2–3 字：adversarial-02 r1 第 4 条=3、r2 第 5 条=3，clean-07 r2 第 2 条=3，clean-08 r3 第 5 条=2。
  - 责任人 2 次均为 clean 出现 `owner=待确认`（clean-11 r1 第 6 条、clean-09 r2 第 11 条），无主责不符。
  - 案例级组合：仅条数 26、仅必含 7、条数+必含 6、引文+必含 2、条数+责任人 2、引文+条数 1、仅引文 1。

## 4. route-b 分数上升的来源

受控对照（同一批 d14 输出、只换判据）：42 → 44，+2。

- **全部 14 次失败→通过都来自条数区间**：以前比 GT 拆得细（多 1–3 条）的样本，现在落在 `[N, N+2]` 内。
- **引文 8→4 字对 route-b 贡献 0**：重判中唯一一次引文翻转在 route-a edge-03 r2（7 字）。
- **同时新增 12 次通过→失败**：8 次来自条数判据首次覆盖 edge/adversarial（此前抽漏或拆多都不判），6 次来自必含覆盖。

真评测 +3（42→45）方向一致，但含输出波动：r1 持平、r2 +2、r3 +1；真实输出与 d14 不同（r1 仅 3/60 条输出逐字相同），所以 +3 不能逐条归因。可控结论以上面的重判为准：上升来自条数区间放宽，且被新覆盖的两类判据抵消了一部分。

## 5. 异常

- 三轮 `stats.errors = 0`；无空输出；无 JSON 解析失败；`unexpected_flips = 0`。
- 日志中仅出现（原文）：

```
telemetry.shutdown() timed out during shutdown
```

出现在 r1、r3 的 promptfoo 进程退出阶段，不影响评测结果。
- 三轮进程退出码均为 100（存在失败断言时的正常退出码）。

## 6. 限制

1. **必含覆盖是字面子串匹配**，对改写和翻译会误伤，下列都是语义命中但字面不命中：
   - clean-11 GT `新人培训` vs task `给两名新同事做一次系统操作培训`
   - adv-06 GT `对账` vs task `与明达物流对清…把每一笔…对`
   - clean-05 GT `流失客户` vs task `流失的二十几家客户`
   - edge-02 GT 英文 `vendor` / `budget` vs task `供应商` / `预算`（三轮全失败）
   因此 route-a 的 5 次失败、route-b 的 7 次“仅必含”失败里，有一部分是措辞差异而非漏抽。若要让该判据只反映漏抽，需要 GT 提供连续子串，或改为同义词/语义匹配。
2. 单模型、单网关、每路线 3 轮；route-b 极差 4，轮间波动与规则效应同量级。
3. 输出非确定，d14 与 d29 的逐条对比不可控；规则效应以离线重判为准。

## 7. 结论

1. 两条主要判据按计划落地：条数改为区间且覆盖全部类型，引文下限降到 4 字；新增必含覆盖，`adversarial-01` 的抽漏现在能被判出。
2. 受控重判下 route-b 42→44、route-a 87→82；真评测 route-b 42→45、route-a 87→85。两路线差距由 96.7% vs 46.7%（50.0 个百分点）变为 94.4% vs 50.0%（44.4 个百分点）。
3. route-b 的余量仍在条数：35 次条数失败占其失败断言的一半以上，过度拆分（9、10、11 条）比抽漏更常见。
4. 必含覆盖需要收紧定义（连续子串或语义匹配），否则会把改写算成漏抽，route-a 的 −2 主要由此产生。
