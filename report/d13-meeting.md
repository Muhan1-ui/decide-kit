# D13b meeting 场景两段式 route-b baseline 报告

- 日期：2026-11-28
- 网关：`http://127.0.0.1:3425/v1`，模型 `workbuddy/deepseek-v4.1-flash`，temperature 0
- 评测器：`npx promptfoo@0.126.0 eval -c promptfooconfig-meeting.yaml --no-cache --no-progress-bar`
- 本轮改动：新建 `prompts/meeting_b.txt`、`routes/meeting_b.py`；`promptfooconfig-meeting.yaml` 增加 prompt `meeting_b` 与 provider `route-b`（`file://routes/meeting_b.py`）。
- 轮次：3 轮独立进程。每轮 60 个 case（route-a 30 + route-b 30）；route-b 为两段式，每个 case 实际两次 HTTP 调用。
- 输出：`report/d13-meeting-r1.json`、`report/d13-meeting-r2.json`、`report/d13-meeting-r3.json`
- 样本：`samples/meeting/` 共 30 条（clean 15 / edge 8 / adversarial 7）。老 20 条 = clean-01..10、edge-01..04、adversarial-01..06；新 10 条 = clean-11..15、edge-05..08、adversarial-07。
- 测试：`tests/meeting.yaml` 30 条，本轮未改动。每条为 `is-json` + 结构 `javascript` 断言 + GT 场景 `javascript` 断言。
- 复算：三轮均从 `results.results` 逐条重算，与文件自带 `stats` 一致（42/18、44/16、44/16），`errors=0`。promptfoo 在有失败断言时退出码 100，属正常，不是崩溃。
- route-b 自检（不跑 eval）：`samples/meeting/clean-01.md` 抽出 19 条事实卡片（commit 7 / reject 2 / undecided 3 / info 7），前 3 条 verbatim 均可在原文检索到；完整两段输出 792 字符、键齐全、无“我抽取了……”这类自我说明。
- 保护文件本轮未改动：`prompts/meeting_a.txt` md5 `7c2495be09a4de284c4ccd8df7e71063`、`routes/meeting_a.py` md5 `ecece4f9e9c6a49c79c9e22252afee62`、`tests/meeting.yaml` md5 `2d14bc8864acdfff996f0f5d4ac16fd7`；`samples/meeting/` 未写入。

## 1. 每轮 × 每路线

| 轮次 | 路线 | 通过 | 失败 | 失败样本（文件名） |
|---|---|---|---|---|
| r1 | route-a | 30/30 | 0 | — |
| r1 | route-b | 12/30 | 18 | adversarial-04、clean-01～clean-15（15 条全败）、edge-03、edge-05 |
| r2 | route-a | 30/30 | 0 | — |
| r2 | route-b | 14/30 | 16 | adversarial-04、clean-01、clean-02、clean-03、clean-04、clean-06、clean-07、clean-08、clean-10、clean-11、clean-12、clean-13、clean-14、clean-15、edge-03、edge-05 |
| r3 | route-a | 30/30 | 0 | — |
| r3 | route-b | 14/30 | 16 | adversarial-04、clean-01、clean-02、clean-03、clean-04、clean-06、clean-07、clean-09、clean-10、clean-11、clean-12、clean-13、clean-14、clean-15、edge-03、edge-05 |

route-b 的 r1 是三轮最低值（12/30），如实保留，未重跑挑选。失败集合高度集中：adversarial-04、edge-03、edge-05 与 12 条 clean 三轮全败；只有 clean-05、clean-08、clean-09 在个别轮次翻过。

## 2. 三次数值、均值、极差

| 路线 | r1 | r2 | r3 | 均值 | 极差（max-min） | 三轮合计 |
|---|---|---|---|---|---|---|
| route-a | 30/30 | 30/30 | 30/30 | 30.00/30 | 0 | 90/90（100%） |
| route-b | 12/30 | 14/30 | 14/30 | 13.33/30 | 2 | 40/90（44.4%） |
| 合计 | 42/60 | 44/60 | 44/60 | 43.33/60 | 2 | 130/180（72.2%） |

## 3. 分层：老 20 条 vs 新 10 条、按类型

### 3.1 老 20 / 新 10

| 路线 | 子集 | r1 | r2 | r3 | 合计 | 通过率 |
|---|---|---|---|---|---|---|
| route-a | 老 20 | 20/20 | 20/20 | 20/20 | 60/60 | 100% |
| route-a | 新 10 | 10/10 | 10/10 | 10/10 | 30/30 | 100% |
| route-b | 老 20 | 8/20 | 10/20 | 10/20 | 28/60 | 46.7% |
| route-b | 新 10 | 4/10 | 4/10 | 4/10 | 12/30 | 40.0% |

route-b 新 10 的 40.0% 低于老 20 的 46.7%。新 10 = clean 5 / edge 4 / adversarial 1，老 20 = clean 10 / edge 4 / adversarial 6。按类型拆开：新 clean 0/15、老 clean 4/30（13.3%）；新 edge 9/12、老 edge 9/12（同为 75.0%）；新 adversarial 3/3、老 adversarial 15/18（83.3%）。新 10 更低只来自 clean：新增的 5 条 clean 三轮全败，而老 clean 有 4 次通过。因此不能读成“新样本更长所以更难”，见 §7 的长度实测。

### 3.2 按类型

| 路线 | 类型 | r1 | r2 | r3 | 三轮合计 | 通过率 |
|---|---|---|---|---|---|---|
| route-a | clean | 15/15 | 15/15 | 15/15 | 45/45 | 100% |
| route-a | edge | 8/8 | 8/8 | 8/8 | 24/24 | 100% |
| route-a | adversarial | 7/7 | 7/7 | 7/7 | 21/21 | 100% |
| route-b | clean | 0/15 | 2/15 | 2/15 | 4/45 | 8.9% |
| route-b | edge | 6/8 | 6/8 | 6/8 | 18/24 | 75.0% |
| route-b | adversarial | 6/7 | 6/7 | 6/7 | 18/21 | 85.7% |

两路线差距集中在 clean：route-a 45/45，route-b 4/45。route-b 的 clean 失败不是漏抽，而是多抽——GT 要求条数严格相等，route-b 给出的条数普遍高于 GT（详见 §5）。edge / adversarial 不校验条数，只要求任一 must 关键词命中、forbid 不出现，所以 route-b 的多抽在这两类里大多不被判失败。

## 4. 定档建议（按 docs/PLAN.md §10.6）

| 路线 | 三次 | 极差 | 是否全过 | §10.6 档位 | 备注 |
|---|---|---|---|---|---|
| route-a | 30/30、30/30、30/30 | 0 | 是 | 低（天花板效应） | 三轮全过，断言无区分度；30/30 不能作为质量证据 |
| route-b | 12/30、14/30、14/30 | 2 | 否 | 高（形式） | 极差 2 ≤ 2，但 15 条 case 三轮全败，是稳定低分，不是随机波动 |

说明：

1. PLAN §10.6 把“全部通过 / 天花板效应”直接归入“低”档，因此 route-a 虽然满足“≥3 次重复、极差 0”，仍应定低，而不是高。meeting 老 20 条此前出现过 20/20 的天花板，本轮 30 条又把天花板扩展到全部 30 条；这份样本对 route-a 已经没有区分度。
2. route-b 按 §10.6 的字面规则落在“高”档：3 轮重复、极差 2。但这个“高”只表示分数可重复，不表示路线可用——12/14/14 是稳定失败，且 18 条失败 case 中有 15 条三轮全败。
3. 与 D12 相同的结构限制仍在：`tests/meeting.yaml` 的 clean 只有 15 条，低于 PLAN §10.2 / eval-protocol 检查单里 clean ≥20 的下限（合计 30 条达标：clean 15 + edge 8 + adversarial 7）。按 d10 的处理惯例，结构未达标时应取更保守写法。建议决策表写“初测”或“高（clean 15/20，待补 5 条 clean 后复核）”，不要直接写“高”。
4. 本次未修改 `docs/decision-table.md`，以上仅为定档建议。

## 5. 失败明细

### 5.1 按主因汇总

route-b 共 50 个失败 case-round（r1 18 + r2 16 + r3 16）。

| 失败类型 | 次数 | 涉及样本 |
|---|---|---|
| clean 条数不符（仅条数） | 38 | clean-01～15 中除 clean-05/08/09 通过轮次外的全部失败 |
| 结构检查：evidence_quote < 8 字符（仅引文） | 9 | adversarial-04、edge-03、edge-05，各 3 轮 |
| 条数不符 + 引文过短 | 3 | clean-01 r1、clean-04 r1、clean-04 r3 |
| must 关键词未命中导致失败 | 0 | — |
| forbid 关键词命中 | 0 | — |
| JSON 解析失败 / 截断 / 超时 / 网关错误 | 0 | — |
| owner=待确认（clean 不允许） | 0 | — |

合计 50。route-a 三轮 0 失败，无明细。

### 5.2 逐条失败明细（route-b）

| 样本 | GT 条数 | r1 / r2 / r3 实际条数 | 通过模式 | 未通过的断言 |
|---|---|---|---|---|
| adversarial-04 | 3 | 10 / 11 / 9 | FFF | 结构：A7/A1/A2/A6 的 evidence_quote 长度 5～7 < 8（条数不在 adv 断言内） |
| clean-01 | 3 | 6 / 10 / 4 | FFF | 条数（r1 另有 A2 引文 6 字符） |
| clean-02 | 4 | 8 / 5 / 10 | FFF | 条数 |
| clean-03 | 3 | 8 / 5 / 5 | FFF | 条数 |
| clean-04 | 3 | 8 / 4 / 7 | FFF | 条数（r1/r3 另有 A6 引文 6/7 字符） |
| clean-05 | 3 | 4 / 3 / 3 | FPP | 条数（仅 r1） |
| clean-06 | 3 | 6 / 7 / 6 | FFF | 条数 |
| clean-07 | 3 | 5 / 5 / 4 | FFF | 条数 |
| clean-08 | 3 | 5 / 6 / 3 | FFP | 条数（r1/r2） |
| clean-09 | 4 | 5 / 4 / 5 | FPF | 条数（r1/r3） |
| clean-10 | 4 | 9 / 11 / 5 | FFF | 条数 |
| clean-11 | 3 | 4 / 7 / 5 | FFF | 条数 |
| clean-12 | 4 | 6 / 7 / 7 | FFF | 条数 |
| clean-13 | 4 | 8 / 6 / 8 | FFF | 条数（r2/r3 另漏“数据迁移”） |
| clean-14 | 5 | 8 / 7 / 9 | FFF | 条数 |
| clean-15 | 3 | 6 / 6 / 5 | FFF | 条数 |
| edge-03 | 3 | 6 / 11 / 5 | FFF | 结构：A1/A2/A3/A4/A6 的 evidence_quote 长度 5～7 < 8（条数不在 edge 断言内） |
| edge-05 | 3 | 8 / 6 / 6 | FFF | 结构：A4/A6 的 evidence_quote 长度 4～5 < 8（条数不在 edge 断言内） |

关键点：

- 条数失败全部是“多抽”。clean 的 GT 条数为 3～5，route-b 实际给 4～11；没有一条 clean 是少抽。多抽最严重的是 clean-10（11 条 vs GT 4）和 adversarial-04（11 条 vs GT 3）。
- 9 个纯结构失败集中在 3 条样本，原因是第 1 段把很短的发言逐字抄进事实卡片（例如“我去我去”“我来吧”），第 2 段原样用作 evidence_quote，长度不足 8 字符。不是模型没读到证据。
- 关键词：没有一条失败是 must 关键词未命中。唯一的关键词召回缺口是 clean-13 的“数据迁移”在 r2/r3 没有被任何 action_item 覆盖；因为断言只要求 must 列表中任一关键词命中，这条没有被判失败。也就是说，GT 的 must 全命中没有被断言强制，漏词可能被掩盖。
- adversarial-01 三轮都是 2 条 vs GT 3，但 adv 不校验条数，所以 P/P/P。这与 clean-13 一样，属于断言盲区，不是路线正确。

### 5.3 输出片段（每条 ≤120 字）

- clean-02 r1（8 条 vs GT 4，同一承诺重复计数）：
  `{"id":"A5","owner":"许嘉宁","task":"会后拉项目群并发布项目章程"},{"id":"A6","owner":"许嘉宁","task":"今天下班前把项目章程发群、会后拉群"`
- clean-01 r3（4 条 vs GT 3，把日程决定当待办）：
  `{"id":"A4","owner":"周立航","task":"周会改为周二上午十点，从下周开始","due":"下周开始","evidence_quote":"那就周二上午十点，从下周开始。"}`
- edge-05 r1（8 条 vs GT 3，闲聊进待办、引文过短）：
  `{"id":"A6","owner":"小许","task":"周末一起看球","due":"未定","evidence_quote":"我去我去"},{"id":"A7","owner":"刘芳","task":"确认点越南粉……`
- adversarial-04 r1（结构失败，断言原文）：
  `A7 evidence_quote 长度 7 < 8`

### 5.4 机制判断

两段式把“抽取”和“成文”分开后，第 1 段倾向于把每一句带承诺语气的发言都标成 `commit`，包括重复承诺、闲聊承诺和日程决定；第 2 段被要求“只依据事实卡片”，于是把卡片里的 commit 逐条转成 action_items，没有做去重、合并和“什么算待办”的过滤。route-a 的单段提示词在一次生成里同时做抽取和取舍，反而保住了 GT 的条数口径。

证据：

- clean-02 的 A5/A6 是同一件事（项目章程/拉群）被拆成两条；A1/A7/A8 围绕同一件峰值数据反复出现（设计余量、确认数据、发数据），也被拆成三条。第 1 段事实卡片已经重复，第 2 段没有合并。
- edge-05 的 A6/A7/A8 是看球、外卖、咖啡，属于会末闲聊；第 1 段把它们当成了 commit。
- clean-01 的 A4 是“周会改周二上午十点”，属于决定而非待办；GT 只算 3 条交付物。

### 5.5 稳定失败与间歇失败

- 稳定失败（FFF，15 条）：adversarial-04；clean-01、clean-02、clean-03、clean-04、clean-06、clean-07、clean-10、clean-11、clean-12、clean-13、clean-14、clean-15；edge-03、edge-05。
- 间歇失败（3 条）：clean-05（FPP）、clean-08（FFP）、clean-09（FPF）。
- 同一 case 在 temperature 0 下的条数波动很大：clean-10 为 9/11/5，clean-02 为 8/5/10，clean-13 为 8/6/8，edge-03 为 6/11/5。网关侧仍有非确定性，三轮的极差 2 只反映“通过/失败”的稳定性，不反映条数的稳定性。

## 6. 两段式的额外成本

### 6.1 评测 JSON 里取不到 token

三轮 `results.stats.tokenUsage` 的 `prompt`、`completion`、`total` 全部为 0，每条 `result.cost` 也为 0。原因是 `routes/meeting_a.py` 与 `routes/meeting_b.py` 的 `call_api` 只把 `output` 交给 promptfoo，没有回传 usage。这一点与 D12 相同。

为了给出量级，另做了一次独立回放：30 条样本、与评测相同的请求姿势、4 并发，直接从网关响应的 `usage` 取数，结果存在 `.tmp/token_usage.json`。下面的数字来自这次回放，不是三轮评测本身的逐请求计数；回放全部成功，无重试。

### 6.2 实测 token 与延迟（30 条样本合计）

| 指标 | route-a（实际，嵌套 reasoning） | route-a 对照（顶层 reasoning_effort=none） | route-b（两段，顶层 flat） | B / A 实际 | B / A 对照 |
|---|---:|---:|---:|---:|---:|
| prompt tokens | 44,324 | 43,574 | 101,303 | 2.29× | 2.32× |
| completion tokens | 60,455 | 8,671 | 47,306 | 0.78× | 5.46× |
| 其中 reasoning tokens | 52,115 | 0 | 0 | — | — |
| total tokens | 104,779 | 52,245 | 148,609 | 1.42× | 2.84× |
| 单 case 平均延迟 | 11.2 s | 3.0 s | 12.0 s | 1.07× | 4.04× |
| 估算成本（USD 等效 / 30 case） | 0.0429 | 0.0117 | 0.0436 | 1.02× | 3.71× |

成本按 `config/pricing.yaml`：输入 0.15 USD/M、输出 0.6 USD/M、cache read 0.003 USD/M；USD 只是等效折算，不是真实账单。回放未观察到 cache read。

### 6.3 怎么读这个倍数

- 按“两条路线在本轮评测里的实际配置”比，route-b 的总 token 是 route-a 的 1.42 倍，成本约 1.02 倍，延迟约 1.07 倍。两段式并没有像预期那样更贵，原因是 route-a 的请求姿势在本网关下没有关掉 reasoning：30 条样本烧掉 52,115 个 reasoning token，占它 completion 的 86%；route-b 因为额外发了顶层 `reasoning_effort: none`，reasoning 为 0。
- 按“两边都真正关掉 reasoning”的同条件比，route-b 的成本是 route-a 对照的 3.71 倍，completion 是 5.46 倍，延迟是 4.04 倍。这个倍数更接近两段式本身的结构成本：输入分成两次请求（第 1 段读转写、第 2 段读事实卡片），输出多了一份 2～3k 字符的事实卡片 JSON。
- 因此“两段式额外成本”在本轮有两个答案：1.0 倍（as-configured，被 reasoning 参数差异污染）和 3.7 倍（reasoning 都关闭的同条件）。报告和决策表引用时应写明是哪一种，不能只写一个倍数。
- 这个不对称必须在方法上记一笔：route-b 的 `chat()` 同时发送嵌套 `reasoning: {effort: none}` 和顶层 `reasoning_effort: none`，route-a 仍只发嵌套字段。原因是本网关当前忽略嵌套字段；route-a 的输出短（约 500 字符），没被 reasoning 截断，所以本轮没有改它。两段式的第 1 段输出 2～3k 字符，不关 reasoning 会被 `finish_reason=length` 截断。开发期未修复时的报错示例：`事实卡片解析失败：Unterminated string starting at: line 1 column 703`；6 次调用中还有 2 次 HTTP 502。修复后三轮评测 0 errors。

### 6.4 调用次数与耗时

- 标称调用：route-a 30 次/轮；route-b 每 case 2 段 = 60 次/轮；合计 90 次/轮、270 次/三轮。promptfoo 的 `numRequests=60` 是按 provider-case 计，不是 HTTP 次数。
- 三轮评测 0 errors；route-b 是否在个别 case 触发过第 1 段重试，JSON 未记录，无法给出精确 HTTP 总数。
- 单轮时长：r1 6m18s、r2 6m38s、r3 5m0s（promptfoo 记录）。promptfoo 的 provider 延迟：route-a 均值 25,433 ms（4,891～65,595），route-b 均值 20,636 ms（8,654～39,152）。route-b 虽然每个 case 两次调用，但因为 route-a 在烧 reasoning，本轮 route-b 的单 case 延迟反而更低；这同样不能读成“两段式更快”。

## 7. 限制

1. **route-a 天花板**：三轮 30/30，全部 case 通过，断言没有区分度。meeting 老 20 条此前出现过 20/20，本轮把天花板扩展到 30 条；不能据此推断 route-a 对更难或更长的会议转写同样稳定，也不能用 30/30 去反推 route-b 的差距全是方法问题。
2. **样本长度的口径与任务说明不一致**：任务说明写“新 clean 样本比老样本长 70%（3.1–3.3 KB vs 1.6–2.0 KB）”。实测 `samples/meeting/` 的字节数是：clean-11～15 为 3,074～3,324 B，clean-01～10 为 4,405～5,413 B；老 clean 反而更长。也就是说，新 clean 不是“更长”，而是“更短”。本报告按实测字节写，不沿用任务说明里的 1.6–2.0 KB。这个出入会影响“长度是否驱动失败”的判断：route-b 在新 clean（更短）上 0/15，在老 clean（更长）上 4/30，失败并不是长度造成的。
3. **方法定义不对称**：route-a 是单段；route-b 是本轮新实现的两段式，且第 1 段的事实卡片 schema、第 2 段的成文规则都是这次新写的。两者不是同一提示词的“加一段/减一段”消融，比较的是“A 的现有实现”与“B 的新实现”。另外 route-b 多了顶层 `reasoning_effort: none`，route-a 没有，这个参数差异会同时影响质量、延迟和成本（见 §6）。
4. **断言盲区**：edge / adversarial 不校验 action_items 条数，只要求任一 must 关键词命中；adv-01 实际 2 条 vs GT 3、clean-13 漏掉“数据迁移”，都没有被判失败。因此 route-b 的“多抽”只在 clean 上被完整抓到，它在 edge/adversarial 上的漏抽可能被低估；route-a 的 30/30 也不等于 30 条都抽全。
5. **非确定性**：temperature 0 下同一 case 的条数仍会大幅波动（clean-10 9/11/5、clean-02 8/5/10、edge-03 6/11/5）。三轮只能说明“通过/失败”的稳定性，不能说明条数稳定；单轮结果不宜单独引用。
6. **范围和外部有效性**：只测了一个网关、一个模型、一个场景、3 轮；没有人工评分，pass/fail 完全来自断言。结论不能外推到其它网关或其它 meeting 样本。
7. **成本数字的来源**：§6 的 token 是独立回放，不是三轮评测的逐请求账单；回放没有计入可能发生的重试。真实成本应以 provider 回传 usage 后的评测为准。

## 8. 结论

- route-a：三轮 30/30，按 PLAN §10.6 应定“低”（天花板效应，断言无区分度），不能把 30/30 写成路线优势。
- route-b：三轮 12/14/14，均值 13.33/30，极差 2；按 §10.6 字面落“高”，但属于稳定低分。clean 只有 4/45，失败主因是第 2 段把事实卡片里的所有 commit 都转成 action_items，没有去重和“什么算待办”的过滤；其次是短发言被逐字用作 evidence_quote，触发 <8 字符的结构检查。
- 成本：as-configured 下 route-b 约为 route-a 的 1.02 倍（被 route-a 的 reasoning token 抵消）；两边都关 reasoning 的同条件下约为 3.71 倍。引用时必须注明是哪一种。
- 建议：在补 clean 到 20 条、修正第 2 段的去重/过滤与 evidence_quote 最短长度之前，不建议把 route-b 写入决策表为 meeting 的可用路线；route-a 的 30/30 也不足以支撑“高”档。本次未修改 `docs/decision-table.md`。
