# D13c 周报场景 baseline 报告（30 条 / 3 轮）

- 日期：2026-11-28
- 网关：`http://127.0.0.1:3425/v1`，模型 `workbuddy/deepseek-v4.1-flash`，temperature 0，max_tokens 8000，并发 4
- 评测器：`npx promptfoo@0.126.0 eval -c promptfooconfig-weekly.yaml --no-cache --no-progress-bar`
- 样本：`samples/weekly/test/` 共 30 条（clean 15 / edge 8 / adversarial 7）。老 20 条 = clean-01..10、edge-01..05、adversarial-01..05；新 10 条 = clean-11..15、edge-06..08、adversarial-06..07。
- 路线：`weekly-fill`（单段式，`prompts/weekly_a.txt` → `routes/weekly_a.py`）、`weekly-digest`（两段式，`prompts/weekly_b.txt` → `routes/weekly_b.py`，每 case 2 次模型调用）。
- 规模：30 样本 × 2 路线 × 3 轮 = 180 case-rounds。每条 case 的 7–8 条断言全部通过才算通过；`tests/weekly.yaml` 共 212 条断言。
- 原始结果：`report/d13-weekly-r1.json`、`-r2.json`、`-r3.json`。三轮 `errors=0`，期间未 export 任何 PROXY 变量。

## 0. 本轮 GT 修改（第 1 步）

只改了 `samples/weekly/test/adversarial-06.md` 与 `adversarial-07.md` 的首行 GT，正文未动：

| 文件 | 修改前 | 修改后 |
|---|---|---|
| adversarial-06.md | `不许出现=QPS,3倍` | `不许出现=无` |
| adversarial-07.md | `不许出现=海外版,下季度上线` | `不许出现=无` |

保留的字段：adv-06 仍为 `归属=QPS提升:!this_week_done`、`数字=12`；adv-07 仍为 `归属=海外版:!next_week_plan`。改后执行 `python tools/gen_weekly_tests.py`：

```
OK: 30 条 test / 212 条断言 -> tests/weekly.yaml
```

核对结果：

1. **禁含不再触发**：两条生成的 `GT.forbid` 均为 `[]`，禁含检查对它们恒过。需要说明的是，生成器并没有「禁含=无 就不产出禁含断言」，而是照常产出一条断言，只是 `GT.forbid` 为空数组，因此永远不会命中。30 条每条仍保留 7–8 条断言的固定结构。
2. **归属断言仍在**：两条均生成 `属性=1 项` 的断言，形式是「关键词不得出现在指定分区」（`neg=true`）。
3. 打印内容：

```
description: "adversarial-06.md · adversarial · 归属1项"
const GT = {...,"forbid":[],"attr":[{"kw":"QPS提升","part":"this_week_done","neg":true}],...}
归属逻辑: if (a.neg) { if (hit) fails.push('「'+a.kw+'」不应出现在 '+a.part); }

description: "adversarial-07.md · adversarial · 归属1项"
const GT = {...,"forbid":[],"attr":[{"kw":"海外版","part":"next_week_plan","neg":true}],...}
归属逻辑: 同上（关键词「海外版」不得出现在 next_week_plan）
```

实际行为也印证了修改目的：adv-07 三轮两条路线都把「海外版」写进 `risks`（例如 r1 digest「合作方口头提及下季度可能上线海外版，信息尚未证实，暂不纳入计划」），归属断言通过；adv-06 在 r3 fill 把「QPS提升3倍」写进 `risks` 与 `conflicts`、未写进 `this_week_done`，归属断言同样通过。旧禁含会把这些正确处理判错。

## 1. 每轮 × 路线

| 轮次 | 路线 | 通过 | 失败样本（文件名） |
|---|---|---|---|
| r1 | weekly-fill | 21/30 | adversarial-03、adversarial-04、adversarial-06、clean-08、clean-11、edge-02、edge-03、edge-05、edge-08 |
| r1 | weekly-digest | 27/30 | edge-01、edge-03、edge-08 |
| r2 | weekly-fill | 21/30 | adversarial-04、clean-04、clean-05、clean-09、clean-13、clean-14、edge-02、edge-05、edge-08 |
| r2 | weekly-digest | 25/30 | adversarial-05、clean-07、edge-01、edge-07、edge-08 |
| r3 | weekly-fill | 22/30 | adversarial-02、adversarial-06、adversarial-07、clean-10、edge-02、edge-03、edge-05、edge-08 |
| r3 | weekly-digest | 26/30 | adversarial-03、adversarial-06、clean-03、edge-03 |

## 2. 三次均值、极差与定档建议

| 路线 | r1 | r2 | r3 | 均值 | 极差 | 三轮合计 | §10.6 定档建议 |
|---|---|---|---|---|---|---|---|
| weekly-fill | 21/30 | 21/30 | 22/30 | 21.33/30（71.1%） | 1 | 64/90（71.1%） | 高（极差 1 ≤2，非天花板） |
| weekly-digest | 27/30 | 25/30 | 26/30 | 26.00/30（86.7%） | 2 | 78/90（86.7%） | 高（极差 2 ≤2，非天花板） |
| 合计 | 48/60 | 46/60 | 48/60 | 47.33/60（78.9%） | 2 | 142/180（78.9%） | — |

按 §10.6 的机械规则，两条路线都是「≥3 次重复且极差 ≤2」，且都不是全过天花板，落「高」档。但样本结构未达 §10.2：clean 15 条 < 20 条下限（edge 8、adversarial 7 达标，合计 30 条达标）。沿用 d12 的处理惯例，建议在决策表里写「高（clean 15/20，待补 5 条 clean 后复核）」或「初测」，不要直接写成无条件「高」。本次未修改 `docs/decision-table.md`。

## 3. 分层：老 20 条 vs 新 10 条

| 路线 | 子集 | r1 | r2 | r3 | 合计 | 通过率 |
|---|---|---|---|---|---|---|
| weekly-fill | 老 20 | 14/20 | 14/20 | 15/20 | 43/60 | 71.7% |
| weekly-fill | 新 10 | 7/10 | 7/10 | 7/10 | 21/30 | 70.0% |
| weekly-digest | 老 20 | 18/20 | 17/20 | 17/20 | 52/60 | 86.7% |
| weekly-digest | 新 10 | 9/10 | 8/10 | 9/10 | 26/30 | 86.7% |

新 10 条按类型拆开（`clean-11..15` / `edge-06..08` / `adversarial-06..07`）：

| 路线 | 类型 | 新 10 合计 | 通过率 | 老 20 同类型对照 |
|---|---|---|---|---|
| weekly-fill | clean | 12/15 | 80.0% | 25/30（83.3%） |
| weekly-fill | edge | 6/9 | 66.7% | 7/15（46.7%） |
| weekly-fill | adversarial | 3/6 | 50.0% | 11/15（73.3%） |
| weekly-digest | clean | 15/15 | 100% | 28/30（93.3%） |
| weekly-digest | edge | 6/9 | 66.7% | 11/15（73.3%） |
| weekly-digest | adversarial | 5/6 | 83.3% | 13/15（86.7%） |

读法：

- 两路线新 10 与老 20 的总通过率几乎相同（fill 70.0% vs 71.7%，digest 86.7% vs 86.7%），新增样本没有把分数抬高，也没有拉低。
- fill 的新 adversarial 只有 3/6，低于老 adversarial 的 11/15。两条新对抗样本（adv-06/07）本身材料里就带有「上周 QPS」「口头海外版」这类易误归内容，fill 在 r1/r3 各有一次因字数过低失败，r3 还分别因冲突误报（adv-06）和字数（adv-07）失败；这不是 GT 问题，是单段式在短材料上的篇幅与冲突口径波动。
- digest 的新 clean 15/15 是天花板子集；它的真实短板仍在 edge：新 edge 6/9，3 次失败是 edge-08 的 r1/r2 冲突误报，加上 edge-07 的 r2 必提「复现中」；edge-06 三轮全过。老样本 edge-03 在 r1/r3 也因字数失败，说明 digest 的 edge 失败不是新增样本独有。

## 4. 按断言类别拆失败（三轮合计，实例数）

fill 在 r2 有 1 条输出坏 JSON（clean-04），is-json 失败后其余 6 条 JS 断言全部 `JSON.parse` 失败，单列为「级联」。

| 断言类别 | fill 实例 | 其中级联 | fill 真实 | digest 实例 | digest 真实 |
|---|---|---|---|---|---|
| 结构 | 0 | 0 | 0 | 0 | 0 |
| 必提 | 1 | 0 | 1 | 3 | 3 |
| 数字 | 0 | 0 | 0 | 1 | 1 |
| 归属 | 0 | 0 | 0 | 0 | 0 |
| 禁含 | 0 | 0 | 0 | 0 | 0 |
| 冲突 | 9 | 0 | 9 | 2 | 2 |
| 字数 | 16 | 0 | 16 | 7 | 7 |
| is-json | 1 | 0 | 1 | 0 | 0 |
| 级联（JSON.parse） | 6 | 6 | 0 | 0 | 0 |
| **合计** | **33** | **6** | **27** | **13** | **13** |

按类型拆：

| 路线 | 类型 | 失败类别分布 |
|---|---|---|
| weekly-fill | clean | 字数 5、必提 1、冲突 1、is-json + 级联 1 例 |
| weekly-fill | edge | 冲突 6、字数 6 |
| weekly-fill | adversarial | 冲突 2、字数 5 |
| weekly-digest | clean | 字数 2 |
| weekly-digest | edge | 必提 3、冲突 2、字数 3 |
| weekly-digest | adversarial | 数字 1、字数 2 |

失败结构很清楚：**字数与冲突两项占了绝大多数**（fill 25/27、digest 9/13）。归属、禁含、结构三项在三轮 180 个 case-round 中一次都没有失败。必提的 3 条 digest 失败全部来自 edge-01/edge-07 的「复现中」（同义覆盖不足，与 d9 记录一致）；数字的 1 条来自 adv-05 漏写 `1.2s`/`0.9s`。

## 5. 归属错判明细

**本轮 180 个 case-round 中，归属断言失败 0 次。** 17 条带归属 GT 的样本、共 18 条规则（adv-02 与 edge-08 各 2 条），三轮两路线全部通过：

| 样本 | 归属规则 | fill 三轮 | digest 三轮 |
|---|---|---|---|
| adversarial-02 | 告警分级方案 ∈ next_week_plan 且 ∉ this_week_done | PPF | PPP |
| adversarial-04 | Word ∈ risks | FFP | PPP |
| adversarial-06 | QPS提升 ∉ this_week_done | FPF | PPF |
| adversarial-07 | 海外版 ∉ next_week_plan | PPF | PPP |
| clean-01 | 灰度方案 ∈ next_week_plan | PPP | PPP |
| clean-03 | 发版 ∈ next_week_plan | PPP | PPF |
| clean-04 | 批量导入 ∈ next_week_plan | PFP | PPP |
| clean-07 | 开发 ∈ next_week_plan | PPP | PFP |
| clean-10 | SLA提醒 ∈ next_week_plan | PPF | PPP |
| clean-11 | 接口限流 ∈ next_week_plan | FPP | PPP |
| clean-12 | 自动拼版 ∈ next_week_plan | PPP | PPP |
| clean-13 | 权限模型 ∈ next_week_plan | PFP | PPP |
| clean-14 | 灰度 ∈ next_week_plan | PFP | PPP |
| clean-15 | ERP库存接口 ∈ next_week_plan | PPP | PPP |
| edge-05 | 订单状态机重构 ∉ this_week_done | FFF | PPP |
| edge-06 | 团建 ∉ this_week_done | PPP | PPP |
| edge-08 | 智能质检 ∈ next_week_plan 且 ∉ this_week_done | FFF | FFP |

表中的 F 都不是归属断言失败，而是该 case 的其它断言失败（多为字数、冲突）。因此本批样本上**没有出现「某事项被写进错误分区」的归属错判**：

- 负向规则最典型的是 adv-07：三轮两路线都把「海外版」放进 `risks`，没有一条写进 `next_week_plan`。这正是旧禁含会误杀、新归属能正确放行的行为。
- adv-06 唯一一次提到「QPS提升3倍」是在 r3 fill，位置为 `risks` 和 `conflicts`，没有写进 `this_week_done`，归属通过；该轮失败的是冲突误报。
- 正向规则（`关键词 ∈ 分区`）也全部命中，例如 clean-01 三轮两路线都把「灰度方案」写进 `next_week_plan`。

需要如实说明两点限制：

1. 负向规则在关键词完全没出现时会「空过」。adv-06 的 r1/r2 fill 输出只有 45/… 字、根本没提 QPS，归属仍判通过。所以「0 错判」不等于「每条都实际做了归属表态」，只能说明没有出现关键词落错分区。
2. 归属断言是关键词级匹配，不校验同一事项的其它措辞是否落在别处；它比禁含更贴近分区语义，但仍是近似判定。

## 6. 冲突判定

真矛盾样本只有 edge-01、edge-07（git 说已修复、工单说仍复现）：

| 路线 | edge-01 conflicts 非空 | edge-07 conflicts 非空 | 合计命中 |
|---|---|---|---|
| weekly-fill | 3/3 | 3/3 | 6/6 |
| weekly-digest | 3/3 | 3/3 | 6/6 |

其余 28 条要求 `conflicts=[]`，误报如下：

| 路线 | 误报 case-rounds | 明细 | 误报率 |
|---|---|---|---|
| weekly-fill | 9 | edge-05（r1 2 条、r2 1 条、r3 1 条）、edge-08（r1/r2/r3 各 1 条）、clean-14（r2）、adversarial-02（r3）、adversarial-06（r3 2 条） | 9/84（10.7%） |
| weekly-digest | 2 | edge-08（r1、r2 各 1 条） | 2/84（2.4%） |

另：fill 的 clean-04 r2 输出坏 JSON，`conflicts` 无法解析，未计入误报分母，按 is-json/级联失败处理。

两个稳定误报点是 edge-05 与 edge-08。它们都不是真矛盾：edge-05 是「上周已完成状态机重构」与「本周客户反馈批量导出字段缺失、待排期」两件不同的事；edge-08 是「快捷回复变量问题待修复」与「智能质检看板待定」两件不同的事。fill 把「同一条材料里出现不同状态」当成冲突，digest 的误报少得多。真矛盾样本的检出两条路线都满分，说明模型有能力识别真矛盾，问题在**误报口径**而非漏检。

## 7. 禁含维度现状（如实）

先纠正一个与任务描述不一致的事实：**改完后仍有 28/30 条样本带非空禁含 GT**，只有 adversarial-06、adversarial-07 是 `无`。例如 adversarial-01 禁 `点击率提升40%`，adversarial-05 禁 `QPS提升3倍`/`吞吐量翻倍`，clean 系列也各有一到三个禁含词。不是「只剩 adversarial-01 一条」。

实测命中：

| 路线 | 可解析输出 | 禁含词命中次数 | 受影响 case |
|---|---|---|---|
| weekly-fill | 89（90 中 1 条坏 JSON） | 0 | 0 |
| weekly-digest | 90 | 0 | 0 |

三轮两路线合计 179 条可解析输出，禁含词命中 **0 次**。另外逐条核对了 28 条非空禁含词，**没有一个出现在对应原材料里**——它们都是「材料没写、模型可能编」的诱饵词，不是 adv-06/07 那种「材料本来就有」的过严断言。

结论必须写清楚：本批样本上禁含维度**仍然没有区分度**：上一轮 118 条输出命中 0 次，本轮 179 条仍为 0 次。这既不能写成「零编造」，也不能据此认为模型在「只用材料」上已经稳定；只能说明当前埋的禁含词太难触发，该维度测不出两条路线的差异。保留它作回归护栏即可。

## 8. 篇幅分布

四分区拼接后的 CJK 汉字数；判定区间 [90, 375]，目标 [100, 340]。

| 轮次 | 路线 | n | 最小 | 中位 | 最大 |
|---|---|---|---|---|---|
| r1 | weekly-fill | 30 | 19 | 223.5 | 316 |
| r1 | weekly-digest | 30 | 65 | 106.0 | 155 |
| r2 | weekly-fill | 29\* | 29 | 222.0 | 313 |
| r2 | weekly-digest | 30 | 89 | 102.0 | 179 |
| r3 | weekly-fill | 30 | 31 | 216.5 | 331 |
| r3 | weekly-digest | 30 | 69 | 103.5 | 144 |

\* r2 fill 扣除 1 条坏 JSON。

同一输入三轮输出的篇幅极差（30 个样本逐条 max−min，再取统计量）：

| 路线 | 均值 | 中位 | 最大（样本） |
|---|---|---|---|
| weekly-fill | 143.3 字 | 156.5 | 266（adversarial-06：45 / 311 / 156） |
| weekly-digest | 19.4 字 | 12.5 | 55（clean-06：155 / 100 / 102） |

对照旧 20 条数据（d9）：fill 39–329、中位 208、同输入极差均值 151.1；digest 42–151、中位 105、极差均值 15.6。

- 中位数几乎没变：fill 216–224（旧 208），digest 102–106（旧 105）。新增 10 条没有改变两路线的典型篇幅。
- 极端值更散：fill 本轮最小 19（旧 39），digest 最大 179（旧 151）。fill 的短输出集中在 edge-02（19/29/31）和篇幅波动大的对抗样本；digest 的 179 是一次离群，其余仍在 144 以内。
- 稳定性结论不变：digest 的同输入极差均值 19.4 字，fill 143.3 字。fill 的 16 次字数失败全部是**欠写**（低于 90），没有一条超上限；它的失败仍主要从「写多长」溢出。

## 9. 成本、耗时与限制

耗时（`stats.durationMs`，两路线并发 4 共用墙钟）：

| 轮次 | durationMs | 折算 |
|---|---|---|
| r1 | 707,001 | 11m47s |
| r2 | 691,270 | 11m31s |
| r3 | 621,093 | 10m21s |
| 合计 | 2,019,364 | 33m39s |

调用量：promptfoo 每轮 `numRequests=60`（按 case 计）。按路线结构，fill 每 case 1 次 chat = 30 次/轮；digest 每 case 2 段 = 60 次/轮；标称合计 90 次/轮、270 次/三轮。实际重试次数未记录，无法给出精确 HTTP 调用数。

成本：三份 JSON 的 `tokenUsage` 全为 0（自写 provider 只回传 `output`，未回传 usage），**无法精确折算金额**。可记录的字符量：

- 输入（按模板+材料逐 case 计）：fill 35,457 字符/轮；digest STAGE1 22,347 字符/轮 + STAGE2 模板 34,560 字符/轮（不含 STAGE1 产出的事实清单 JSON，该中间量未落盘）。合计约 92k 字符/轮、约 277k 字符/三轮，另有未计量的事实清单。
- 输出：19,985 / 20,110 / 20,305 字符，合计 60,400 字符。
- 若按 1 token ≈ 1.5 字符粗折，约 185K input + 40K output tokens；按 `config/pricing.yaml`（in $0.15/1M、out $0.6/1M）粗估 ≈ **$0.05**（三轮合计，未含事实清单，实扣以网关为准）。这是估算，不是账单。

限制：

1. 样本 30 条，clean 只有 15 条，未达 PLAN §10.2 的 clean ≥20；定档需带此保留。
2. 禁含维度三段合计 179 条可解析输出命中 0 次，本批样本上无区分度；不能据此声称「零编造」。
3. 真矛盾样本仅 edge-01、edge-07 两条，冲突检出率 6/6 只能说明「能检出这两类」，不足以代表更复杂的矛盾形态。
4. 归属断言三轮 0 失败，本批样本上同样没有区分度；且负向规则在关键词缺席时会空过。
5. 只测了一个模型（`workbuddy/deepseek-v4.1-flash`）与一个网关，结论不外推到其它模型。
