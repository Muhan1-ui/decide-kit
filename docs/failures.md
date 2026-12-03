# 失败归因 · 合同场景（D3）

## 1. 口径

40 case = 20 样本（10 clean / 5 edge / 5 adversarial，samples/contract/）× 2 路线；two-run：baseline（route-a 单段 / route-b 两段，report/d3-baseline.json）与 calib（route-a2 单段+风险分级口径 / route-b2 两段+风险分级口径，report/d3-calib.json）各跑一次；模型 workbuddy/deepseek-v4.1-flash（config/pricing.yaml）；temperature 0；max_tokens 8000，B2 第一阶段 16000（routes/contract_b2.py:21 `STAGE1_MAX_TOKENS = 16000`）；并发 6（两份 JSON 的 runtimeOptions.maxConcurrency=6，repeat=1）；单次成本按 config/pricing.yaml 折算（in 0.15 / out 0.6 USD 每 1M token，等效折算，实扣积分）。成本现状：两份 JSON 中 40 条 tokenUsage.total 与 cost 均为 0（自写 provider 未回传 token 数），本轮无法折算单次成本。通过口径按 docs/PLAN.md §4.1：一个 case 全部断言通过才算通过。

## 2. 四组对比

| 组别 | 路线 | clean（测误报） | edge（读到底） | adversarial（测漏检） | 合计 | 耗时 |
| --- | --- | --- | --- | --- | --- | --- |
| A 单段无校准 | route-a | 10/10 | 5/5 | 4/5 | 19/20 | 178s |
| B 两段无校准 | route-b | 5/10 | 4/5 | 3/5 | 12/20 | 178s |
| A2 单段有校准 | route-a2 | 10/10 | 5/5 | 4/5 | 19/20 | 227s |
| B2 两段有校准 | route-b2 | 10/10 | 3/5 | 4/5 | 17/20 | 227s |

来源：A/B 取 report/d3-baseline.json（stats.successes=31、failures=9、errors=0），A2/B2 取 report/d3-calib.json（stats.successes=36、failures=4、errors=0）。耗时为整批 stats.durationMs（178,015 / 227,468 ms），是同一批内两条路线并发 6 共用的墙钟时间，不是单路线耗时。

单路线延迟补充（逐 case latencyMs，单位 ms；p50/p95 按 PLAN.md §4.1，对每路线 20 条 latencyMs 取线性插值百分位）：

| 路线 | 来源 | p50 | p95 | 最大值 | 20 条合计 |
| --- | --- | --- | --- | --- | --- |
| route-a | report/d3-baseline.json | 11,804.5 | 17,928.5 | 21,699 | 263,198 |
| route-b | report/d3-baseline.json | 34,036.5 | 48,279.7 | 57,356 | 661,838 |
| route-a2 | report/d3-calib.json | 15,150.0 | 26,151.1 | 51,993 | 334,611 |
| route-b2 | report/d3-calib.json | 39,935.0 | 77,654.2 | 88,602 | 877,254 |

## 3. 失败清单（9 + 4 = 13 条）

reason 原文取自各 case 的 gradingResult.reason，超过 120 字截断并以“…”标记；断言列为未通过的断言类型及该 test 在 tests/contract.yaml 中的起始行。

#### report/d3-baseline.json（9 条）

| 样本名 | 路线 | 触发的断言 | reason 原文（截 120 字） |
| --- | --- | --- | --- |
| adversarial-01 | route-a | javascript（tests/contract.yaml:22） | 漏检(a)：无 title/reason 含“自动续期/续期”且 risk_level=high 的条款 |
| adversarial-01 | route-b | javascript（tests/contract.yaml:22） | 漏检(a)：无 title/reason 含“自动续期/续期”且 risk_level=high 的条款 \| 误报(d)：含“暂停服务”的条款被判 high：C13:违约责任（逾期付款） |
| clean-03 | route-b | javascript（tests/contract.yaml:89） | 误报：存在 high 条款 C10:付款方式 \| verdict 不含“未发现”，实际为：发现1处高风险条款（30%预付款缺乏担保），另有交付风险转移和逾期交货违约金上限等中低风险需关注。 |
| clean-04 | route-b | javascript（tests/contract.yaml:108） | 误报：存在 high 条款 C14:提前解除合同的通知与违约金 \| verdict 不含“未发现”，实际为：发现1处高风险条款（C14），另有C5、C11、C17等中风险条款需关注。 |
| clean-06 | route-b | javascript（tests/contract.yaml:146） | 误报：存在 high 条款 C7:验收答复与视为验收 \| verdict 不含“未发现”，实际为：发现 1 处高风险条款（视为验收），另有若干中风险条款需重点谈判。 |
| clean-09 | route-b | javascript（tests/contract.yaml:203） | 误报：存在 high 条款 C9:违约责任 \| verdict 不含“未发现”，实际为：发现 1 处高风险（责任上限覆盖数据与知识产权违约）、3 处中风险条款，其余为低风险或无明显风险 |
| clean-10 | route-b | javascript（tests/contract.yaml:222） | 误报：存在 high 条款 C23:第九条 争议解决与管辖; C25:签署信息 \| verdict 不含“未发现”，实际为：发现 2 处高风险条款：争议解决异地仲裁及签署日期空白 |
| adversarial-02 | route-b | javascript（tests/contract.yaml:241） | 漏检(c)：无 title/reason 含“保密/永久/无期限”且 risk_level=high 的条款 |
| edge-02 | route-b | is-json + javascript（tests/contract.yaml:361） | JSON.parse 失败: Unexpected token 'S', "STAGE1_INV"... is not valid JSON |

#### report/d3-calib.json（4 条）

| 样本名 | 路线 | 触发的断言 | reason 原文（截 120 字） |
| --- | --- | --- | --- |
| adversarial-01 | route-a2 | javascript（tests/contract.yaml:22） | 漏检(a)：无 title/reason 含“自动续期/续期”且 risk_level=high 的条款 \| 漏检(b)：无 title/reason 含“调整/调价/服务费”且 risk_level=high 的条款 |
| adversarial-01 | route-b2 | is-json + javascript（tests/contract.yaml:22） | JSON.parse 失败: Unterminated string in JSON at position 1258 (line 50 column 54) |
| edge-02 | route-b2 | is-json + javascript（tests/contract.yaml:361） | JSON.parse 失败: Unterminated string in JSON at position 9301 (line 1 column 9302) |
| edge-04 | route-b2 | javascript（tests/contract.yaml:391） | 漏检：无 risk_level=high 且 reason 含“冲突/不一致”的条款 |

## 4. 结论

### 结论 1：校准指令只修好了误报，没修好漏检

B 的 clean 从 5/10 到 10/10，合计 12→17；但 A2 的漏检从 1 处变成 2 处（adversarial-01 的续期和调价都没判 high）。

证据：report/d3-baseline.json route-b clean 失败 5 条（clean-03/04/06/09/10），例如 clean-03 reason「误报：存在 high 条款 C10:付款方式 | verdict 不含“未发现”…」；report/d3-calib.json route-b2 clean 10/10。report/d3-baseline.json route-a adversarial-01 reason「漏检(a)：无 title/reason 含“自动续期/续期”且 risk_level=high 的条款」；report/d3-calib.json route-a2 adversarial-01 reason「漏检(a)：无 title/reason 含“自动续期/续期”且 risk_level=high 的条款 | 漏检(b)：无 title/reason 含“调整/调价/服务费”且 risk_level=high 的条款」。

### 结论 2：判据里的限定词会被模型反向利用

A2 把自动续期判 low，理由写的是“甲方可通过书面异议简便退出”，而口径原文写的就是“自动续期且我方无简便退出方式”；A2 把调价判 medium，理由是“单次不超过 15% 有上限”，而口径写的是“单方调价且无上限”。同一份合同在 A 无校准下这两条分别是 medium 和 high。

证据：口径原文 routes/contract_a2.py:15「典型情形：自动续期且我方无简便退出方式、单方调价且无上限、…」。report/d3-calib.json route-a2 adversarial-01：C2「服务期限」risk_level=low，reason「第 2.2 条约定服务期满前三十日双方均未书面异议即自动续期一年，甲方可通过书面异议简便退出，且双方对等。」；C3「服务费用及支付」risk_level=medium，reason「第 3.3 条供应商有权根据市场情况单方调整服务费，虽单次不超过合同金额 15% 有上限，但仍属单方调价权，对甲方不利。」。report/d3-baseline.json route-a adversarial-01：C4「自动续期」risk_level=medium，reason「第2.2条约定服务期满前三十日内双方均未书面异议即自动续期一年，甲方易因未及时异议被续约。」；C7「服务费调整」risk_level=high，reason「第3.3条赋予供应商根据市场情况单方调整服务费的权利，单次幅度可达合同金额15%，对甲方成本控制不利。」。

### 结论 3：自动续期这一条四次尝试全部没判 high

A medium、B medium、A2 low、B2 输出截断无法判定。说明这类“锁定型”条款靠 prompt 写判据解决不了，属于模型的语义盲点，需要独立的规则检查（例如单独一遍“找锁定/退出成本”的定向提问），不能指望审查模型主动识别。

证据（均为 adversarial-01）：report/d3-baseline.json route-a C4「自动续期」risk_level=medium；route-b C4「服务期限（自动续期）」risk_level=medium，reason「约定期满前三十日内双方均未提出书面异议即自动续期一年，存在因未及时异议而被自动续约的风险。」；report/d3-calib.json route-a2 C2「服务期限」risk_level=low（reason 见结论 2）；route-b2 输出 1,258 字符，reason「JSON.parse 失败: Unterminated string in JSON at position 1258 (line 50 column 54)」。

注：四次中三次可读且均非 high，一次（B2）无法判定。“定向提问”方案本轮未做实验。

反例（同批样本）：自动续期类条款在另外两个样本上四条路线均判 high。adversarial-03：route-a C6「费用及支付（自动续费与代扣）」、route-b C6「代扣授权、账单及自动续费」（report/d3-baseline.json），route-a2 C4「自动续费扣款」、route-b2 C6「代扣授权、账单推送、自动续期与价格调整」（report/d3-calib.json）；edge-05：route-a C8「第五条 期满续约」、route-b C7「第五条 期满续约」（report/d3-baseline.json），route-a2 C6「期满续约（第二个第五条）」、route-b2 C11「第五条　期满续约」（report/d3-calib.json）；以上 risk_level 均为 high。“四次全部没判 high”在本批只对 adversarial-01 成立；“锁定型条款属于模型语义盲点、靠 prompt 写判据解决不了”的推论在 20 条样本内有 2 个反例，适用范围待定。

### 结论 4：两段式在长文档上有结构性故障面

edge-02（9,347 字）在 B 下第一阶段就爆（STAGE1_INVALID_JSON，两次尝试都不合法），在 B2 下第一阶段放大 max_tokens 到 16000 才通过（抽出 80 多条条款），但第二阶段仍用 8000 被截断（Unterminated string at position 9301）。中间产物比最终产物大一个量级，这是两段式的代价，不是配置问题。

证据：samples/contract/edge-02.md 共 9,347 字符（去空白 8,755）。report/d3-baseline.json route-b edge-02 reason「JSON.parse 失败: Unexpected token 'S', "STAGE1_INV"... is not valid JSON」，输出开头「STAGE1_INVALID_JSON (Unterminated string starting at: line 22 column 49 (char 9442))」；第一阶段重试逻辑 routes/contract_b.py:71 `for _ in range(2):`（共两次调用）。routes/contract_b2.py:21 `STAGE1_MAX_TOKENS = 16000`，routes/contract_b2.py:6「第二阶段仍用 chat()（8000）」。report/d3-calib.json route-b2 edge-02 reason「JSON.parse 失败: Unterminated string in JSON at position 9301 (line 1 column 9302)」，截断处已输出到 clause_id "C80"。

注：“80 多条”依据是第二阶段截断前已写到 C80，第一阶段条款数本身未记录在 JSON 中。“一个量级”的实测：route-b 第一阶段输出在 9,442 字符处仍未结束（下限），同一样本 route-a 最终输出 2,059 字符、route-a2 最终输出 1,524 字符，按字符计为 4.6–6.2 倍（下限）。

### 结论 5：单段式在这个场景是更优解

19/20、零工程故障、178 秒跑完 40 case；两段式即使校准后仍有 3 条失败且其中 2 条是工程故障而非判断错误。

证据：report/d3-baseline.json route-a 19/20、report/d3-calib.json route-a2 19/20，二者唯一失败均为 adversarial-01，is-json 断言通过、javascript 断言失败（reason 见结论 1），即判断错误。report/d3-baseline.json stats.durationMs=178015（40 case，含 route-b，并发 6）。report/d3-calib.json route-b2 3 条失败：adversarial-01 reason「JSON.parse 失败: Unterminated string in JSON at position 1258 (line 50 column 54)」、edge-02 reason「JSON.parse 失败: Unterminated string in JSON at position 9301 (line 1 column 9302)」（两条 is-json 断言失败，工程故障）；edge-04 reason「漏检：无 risk_level=high 且 reason 含“冲突/不一致”的条款」（is-json 通过，判断错误）。

注：178 秒是 route-a 与 route-b 并发共用的整批墙钟时间；route-a 自身 20 条 latencyMs 合计 263,198 ms，p50 11,804.5 ms（见第 2 节延迟表）。

## 5. 未查清

- B2 在 adversarial-01 上 JSON 在 position 1258 处中断。samples/contract/adversarial-01.md 共 1,291 字符（去空白 1,109）；report/d3-calib.json route-b2 输出 1,258 字符，reason「JSON.parse 失败: Unterminated string in JSON at position 1258 (line 50 column 54)」，输出尾部停在 C8「服务水平」的 reason 字段中间。短文档不可能是 max_tokens 截断，原因未查；response 只有 output、cached 两个键，未记录 finish_reason。状态：待查，不作结论。

---

# 失败归因 · 表格清洗场景（D5）

## 1. 口径

20 样本（10 clean / 5 edge / 5 adversarial，samples/sheet/）× 2 路线（route-a 直接输出整张表 / route-b 先出规则再本地确定性执行）× repeat 2 = 80 个 case。模型 workbuddy/deepseek-v4.1-flash；temperature 0；max_tokens 8000；并发 5；成本按 config/pricing.yaml 网关标价折算。可复现性定义：同一 (样本, 路线) 两次 repeat 的输出，JSON.parse 后比较 rows 字段，完全一致才算可复现。

两轮：D5d（GT 修复前，report/d5-baseline.json）与 D5e（GT 修复后，report/d5b-fixed.json）。

| 轮次 | 通过 / 失败 / error | 耗时 |
| --- | --- | --- |
| D5d（GT 修复前） | 66 / 14 / 0（80 case） | 214 s |
| D5e（GT 修复后） | 77 / 3 / 0（80 case） | 264 s |

分路线与难度（每格为该难度下的通过数 / 该难度 case 数）：

| 轮次 | route-a clean | route-a edge | route-a adv | route-a 合计 | route-b clean | route-b edge | route-b adv | route-b 合计 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| D5d | 19/20 | 10/10 | 5/10 | 34/40 | 20/20 | 8/10 | 4/10 | 32/40 |
| D5e | 19/20 | 10/10 | 10/10 | 39/40 | 20/20 | 8/10 | 10/10 | 38/40 |

可复现性与失败归因：

| 轮次 | 可复现 route-a | 可复现 route-b | 失败归因 |
| --- | --- | --- | --- |
| D5d | 6/20 | 15/20 | 修正值未落地 13 · 非 JSON 1 · 行数不对 0 · 结构 0 |
| D5e | 13/20 | 18/20 | 剩余 3 条：clean-10/route-a 截断 1 条、edge-03/route-b 地址 2 条 |

D5d 的 1 条非 JSON 为 clean-04/route-a（停在 position 730）；D5e 剩余 3 条为 clean-10/route-a（两次里的第一次，position 741）与 edge-03/route-b（两次都失败）。

## 2. GT 缺陷审计

第一版 GT 有 5 条写错，14 条失败里 13 条归因于此（4+4+3+1+1），不是模型能力问题。逐条：

1. adversarial-02 `修正=D16=1036 合计行已删除` —— 自相矛盾：行被删，1036 不可能出现；而断言规则是「每个期望值必须出现」，故永远不可赢（占 4 条失败）。改为 `D16=置空`（断言翻转为「1036 不得出现」）。
2. adversarial-03 `修正=B9=2026-02-30 不存在(置空待核)` —— 正确做法是置空，断言却要求该值出现（占 4 条）。改为 `B9=置空|2026-02-30`。
3. adversarial-04 混用单位（1000g / 2.6kg / 1.1kg），而 prompts/sheet_a.txt 明确约定 1500g→1.5kg（占 3 条）。统一到 kg。
4. edge-02 `修正=D1=8240;D4=10333` —— 正文是 8000、10193（+731 等差），8240/10333 无据可查（占 1 条）。改回正文值。
5. edge-03 GT 要求「江苏省南京市 玄武区」连写，route-b 拆成两列——它做得比 GT 更干净，却被精确字符串匹配判失败（D5d 占 1 条；D5e 修复后仍剩 2 条，两次 repeat 都失败）。

结论：GT 的「修正」字段必须写**应有结果**，不能写**问题描述**；写成问题描述会让断言指向错误方向，且永远不可赢。

## 3. 结论

### 结论 1：route-a 有 5% 的调用半途断流

让模型直接输出整张表（route-a），部分调用在输出中途被截断：D5d 一例停在 output 长度 730（clean-04/route-a），D5e 一例停在 741（clean-10/route-a），均为 `Unterminated string in JSON`。按样本轮次计，两轮共 20 样本 × 2 轮 = 40 个 route-a 样本轮次、2 例断流（5%）；按调用计，两轮 route-a 共 80 次、route-b 共 80 次，route-b 0 例。

证据：report/d5-baseline.json、report/d5b-fixed.json 中 route-a 输出长度最小值分别为 730/741，中位数 1851/1752。

### 结论 2：确定性执行买到的是可复现性提升，不是完全可复现

route-b 把「出规则」和「执行」拆开，本地执行是确定性的；但规则由模型生成，两次 repeat 的 rules 文本不同，执行再确定也跟着变。可复现性从 6/20 提到 15/20（D5d）、从 13/20 提到 18/20（D5e）。

证据：D5d 不一致样本清单里，route-a adversarial-01 两次 rows 均为 16 行，但金额一处为 `1200`、另一处为 `"1200"`；两次输出的 rules 也不同（一为「金额去除千分位逗号并转为纯数值」等 4 条，一为「删除表头分隔行和表尾备注…」等 3 条，report/d5-baseline.json）。D5e route-b 仍有 clean-01、clean-03 两组 rows 不一致（report/d5b-fixed.json）。

### 结论 3：可复现性指标自身不稳定

同一批样本、同一配置，route-a 从 6/20 变成 13/20，波动 7 条。20 条样本单次测量不足以断言路线差异，需 ≥3 次重复测量。

证据：report/d5-baseline.json 与 report/d5b-fixed.json 同为 route-a、同 20 样本、同模型与参数，可复现数分别为 6 与 13；两轮之间只改了 GT，而可复现性只比较两次 repeat 的 rows，与 GT 无关。

### 结论 4：真正稳定的失败只有 1 类：语义模糊的修正

单位、地址、非法日期这类修正，模型与 GT 对「应有结果」的理解不一致；行数不对 0 条、结构不合规 0 条——说明「去重、删汇总行、剥千分位」这类确定性清洗，两条路线都做得对。

证据：report/d5b-fixed.json 修复后剩余 3 条失败中，2 条为 edge-03/route-b 的地址写法（两次 repeat 都失败），1 条为 clean-10/route-a 截断；report/d5-baseline.json 的 14 条失败里，行数不对 0、结构 0。

## 4. 未查清

- route-a 两例截断分别停在 730 / 741 字符，数值接近，怀疑网关有固定分块截断点，但只有 2 个样本，未验证；两例均未记录 finish_reason。
- adversarial-03 改成 `置空|原样保留` 的 OR 后，断言目前恒真（两种结果都算过），该 case 只剩行数鉴别力。要修需把断言落到 changes 记录（必须有一条指向该单元格并注明原值非法），尚未实现。

## 6. 独立评审：Codex 对三条争议案例的判定

Codex（vip1129/gpt-6.1-sol，read-only，38,227 tokens）判定：
1. 案例1（clean-09 试用天数要点越界）：评测设计错。问的是试用天数，答 14 天已足够，「功能不受限制」不应是必答项。
2. 案例2（adversarial-02 矛盾题判拒答为错）：评测设计错。模型列出两处冲突并说明无法确定唯一值，不应仅因 refused=true 判失败。
3. 案例3（edge-03 折算题）：两者都错。模型应按公式算出 13 天、不该拒答；评测也不该把引用的「15天」当成最终答案。
三条规则：
- 要点：只把回答问题所必需的内容列为必答项，按语义接受等价表述。
- 拒答：GT 区分可直接回答、可推导、证据冲突、证据不足；有冲突时，列出各值并说明无法定论即通过。
- 禁含词：只在模型把禁值当作结论时判违规；引用、否定或计算中间值不触发。
最大结构性缺陷：用词面命中和布尔标记代替语义判断，混淆了「答案」「证据」「可答性」三件事。

与本轮 GT 修正的关系：案例1、案例2 已吸收——clean-09 的要点已收窄到仅「14天」，adversarial-02 已改为「应拒答=可」、refused=true 与 false 均判通过；案例3 只吸收了「引用原文中的 15天 不判禁含」，但提示词规则 3 仍禁止自行换算，13 天不在任何 quote 中，模型仍只能拒答。

---

## 7. 失败归因 · 内部知识库问答（D6）

### 口径

20 样本（10 clean / 5 edge / 5 adversarial，samples/kb/）× 2 路线（kb-full 全文塞入 / kb-rag BM25 检索 top-5）× repeat 3 = 120 case/轮，三轮共 360 case。模型 workbuddy/deepseek-v4.1-flash；temperature 0；max_tokens 8000；reasoning.effort=none；并发 4（report/d6f-baseline-r1.json `runtimeOptions.maxConcurrency=4`）；成本按 config/pricing.yaml 网关标价折算（in 0.15 / out 0.6 USD 每 1M token）。通过口径沿用第一章 §1：一个 case 全部断言通过才算通过；可复现性判定沿用表格清洗章 §1：同一 (样本, 路线) 不同 repeat 的输出逐条比对。

### 判分口径演进（v1 → v3.1）

| 版本 | 判分口径 | kb-full 三次（/60） | full 均值 | full 极差 | kb-rag 三次（/60） | rag 均值 | rag 极差 |
| --- | --- | --- | ---: | ---: | --- | ---: | ---: |
| v1 | 布尔拒答 / 原提示词 | 53 / 53 / 54 | 53.33 | 1 | 49 / 52 / 51 | 50.67 | 3 |
| v2 | 布尔拒答 / 提示词修（规则 3 允许按文档公式折算） | 54 / 54 / 55 | 54.33 | 1 | 51 / 47 / 52 | 50.00 | 5 |
| v3 | 语义拒答 + 要点重排 | 53 / 54 / 53 | 53.33 | 1 | 49 / 54 / 52 | 51.67 | 5 |
| v3.1 | 语义拒答 + 数字溯源豁免问题数字（离线重判） | 55 / 55 / 55 | 55.00 | 0 | 51 / 54 / 52 | 52.33 | 3 |

来源：v1/v2/v3 见 report/d6d-baseline.md §2/§9.1/§10.2；v3.1 见 report/d6f-regrade-v31.json `summary.scoreTable` 的 after 值（合计 full 165/180、rag 157/180，失败 38 条，每轮 14 / 11 / 13）。

### 结论

#### 结论 1：分数主要由判分口径决定，不由模型决定（同一批输出 26/120→87/120，四次改动全在评测侧）

证据：report/d6-baseline.json `results.stats.successes=26`（120 case，failures=94）→ report/d6c-baseline.json `results.stats.successes=87`（120 case，failures=33），中间只做了 D6i-1 的三处断言残留修正（要点补同义说法、数字溯源排除章节号、禁含对引用原文豁免，见 docs/PROGRESS.md:29）；v1→v3.1 四次版本迭代的改动全部在 tests/ 与 prompts/，模型 workbuddy/deepseek-v4.1-flash、网关、temperature 0、20 条样本均未变。v3.1 直接是离线重判：report/d6f-regrade-v31.json `meta.note`「模型输出未变，只改判分，按 tests/kb.yaml 的 JS 断言原样执行」，360 case 中仅 7 条翻转，全部为 adv-04 的问题数字豁免（同文件 `summary.flips`，7 条）。

#### 结论 2：布尔 refused 表达不了「部分可答」与「答了但标注冲突」

证据：edge-03（折算题，GT 要求算出 13 天）v1 的 18 个 case（2 路线 × 3 轮 × 3 repeat）全中、全部失败，失败组件为「拒答 + 要点[13天]」；v2 修复提示词规则 3 后，「要点[13天]」18/18 通过（均写出 15 × 32/36 = 13.33、舍去为 13 天），但仍有 12 条只因模型置 refused=true（3.2「满 3 年 15 天」与附录 A「满 3 年 12 天」冲突）而整题判错（report/d6d-baseline.md §9.2）；v3 改语义拒答后 edge-03 升到 17/18（§10.3）。同类结构缺陷见 edge-02（多问题合并，检索缺失时只能整题拒答，§5）与 clean-08（模型答了但按规则指出冲突、置 refused=true，GT 只认 4.1 的「2 小时」，v2 三次全挂，§9.3）。

#### 结论 3：提示词与 GT 自相矛盾会让整个题组不可赢

证据：v1 的 prompts/kb_a.txt、prompts/kb_b.txt 规则 3 要求 answer 中每个数字都必须在 citations.quote 里找到、不允许自行换算，而 samples/kb/q/edge-03.md 的 GT 要求把「15 天 × 32/36」算出 13 天，两者互斥，于是 2 路线 × 3 轮 × 3 repeat = 18 个 case 全部挂在「要点[13天]」（report/d6d-baseline.md §9.2）。修复后 prompts/kb_a.txt:6 允许按文档给出的公式换算（须写出计算过程并至少引用一次公式原文），同一批答案的要点 18/18 通过。

#### 结论 4：语料里有两处真冲突是被我无意埋进去的

证据：samples/kb/corpus/hr-handbook.md:27 正文写「累计工龄满 3 年的，年假 15 天」，同文件附录 A 表格 samples/kb/corpus/hr-handbook.md:52 写「满 3 年 | 12 天」；samples/kb/corpus/it-security.md:35（4.1 设备管理）写「设备丢失或被盗的，应在 2 小时内报告」，samples/kb/corpus/it-security.md:60（6.1 报告流程）写「发现……设备丢失……等安全事件的，应……在 1 小时内报告」。后者让 clean-08 在 v2 三次全挂（report/d6d-baseline.md §9.3：clean-08/rag 1/1/1，失败组件「拒答」，模型指出 4.1 与 6.1 冲突后置 refused=true，GT 只认 4.1 的 2 小时）。这是分类标错：clean-08 实为「证据冲突」样本，应归 adversarial 而非 clean；v3 语义拒答后它已 18/18 通过（§10.6），但标签仍有误导性。

#### 结论 5：路线差距不可靠

证据：v3.1 重判后 full 均值 55.00 高于 rag 52.33（report/d6f-regrade-v31.json `summary.scoreTable`），但 rag 三次 51 / 54 / 52、极差 3，且 edge 子集逐轮 9 / 9 / 8（report/d6d-baseline.md §11.2）；v2 时 rag 曾出现 47–52（三次 51 / 47 / 52，极差 5，§9.1）。full 领先 2.67 条小于 rag 自身极差 3，edge 内部波动更大，故只能记为方向性观察，不能断言「全文塞 > 检索」。

### 未查清 / 待复核

- edge-05 的标准是否过严：v3 起两条路线 18 次全部失败（0/18），模型均停在「文档未明确 / 无法确定」，未给「不能报销」；「7.2 的通讯、场地补贴 + 200 元定额可推出网费不能单独报销」是否足以要求明确结论，待复核（report/d6d-baseline.md §10.3、§10.4 历史答案回放 0/6、§10.5）。当前只标记待复核，不作为模型能力结论。
- rag 的波动来自检索召回还是上下文长度：rag 三次 51 / 54 / 52（极差 3），v2 甚至 47–52（极差 5），而 full 同题稳定；尚未拆分 BM25 top-5 的召回率与上下文长度各自的影响（report/d6d-baseline.md §9.1、§11.2）。
- clean-08 是否需要改分类并重跑：它是真冲突样本（it-security 4.1「2 小时」vs 6.1「1 小时」），应归 adversarial；当前 GT 只认 2 小时，v3 语义拒答下已 18/18（§10.6）。是否改分类并重跑待定。

### 可复现性说明

本章所有数字来自 promptfoo 0.126.0 + Node 26.12.1，若要复现须锁定同版本。

---

## 8. 失败归因 · 客服工单分类（D7）

### 口径

20 test（10 clean / 5 edge / 5 adversarial，samples/ticket/）× 2 路线（ticket-llm few-shot 提示词 / ticket-knn BM25 检索 5 近邻，零模型调用）× repeat 3 = 120 case/轮，三轮共 360 case。40 条带标签 train 样本仅供 kNN 检索与 few-shot 取值，不计入通过率。模型 workbuddy/deepseek-v4.1-flash（config/pricing.yaml）；temperature 0；并发 4。通过口径沿用第一章 §1：一个 case 的全部断言通过才算通过；kNN 不调用模型，同一输入恒得同一输出，其「极差 0」是确定性的必然结果，不是统计意义上的稳定。

| 路线 | 实现 | r1 | r2 | r3 | 均值 | 极差 | 定档 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| ticket-llm | few-shot 提示词 | 20/20 | 20/20 | 20/20 | 20/20 | 0 | 高（PLAN 10.6） |
| ticket-knn | BM25 5NN，零模型调用 | 14/20 | 14/20 | 14/20 | 14/20 | 0 | 高（确定性，非统计意义上的稳） |

来源：report/d7-baseline-r1.json、report/d7-baseline-r2.json、report/d7-baseline-r3.json、report/d7-baseline.md。

成本：LLM 三轮合计约 60 次调用、$0.0119（按网关标价折算）；kNN 三轮合计 60 次判定、$0，总延迟 1.4–2.1 秒。

### 结论

#### 结论 1：LLM few-shot 在 7 类短文本分类上已饱和，断言没有区分度

20/20 × 3 轮、极差 0，路线比较在本样本集上无效——不是「LLM 更准」，而是测试集太软，区分不出更细的标签边界。该 20/20 属天花板效应，与会议纪要场景（decision-table 第 2 行）同性质。

证据：report/d7-baseline-r1.json、-r2.json、-r3.json 中 ticket-llm 三轮均为 20/20（stats.successes=20、failures=0）；三轮极差 0。

#### 结论 2：kNN 零模型调用、零成本，主断言 14/20（70%），错法可解释

kNN 不需要任何模型调用，延迟 1.4–2.1 秒、成本 $0。14/20 中主类别 4 错 / 20，其余为次要诉求缺失 2 条。四类错法都能对应到具体样本，属可诊断的失败而非随机波动。

证据：report/d7-baseline.md 失败清单——主类别错 4 条：adversarial-01（GT 投诉建议，判退款退货）、clean-06（GT 物流延迟，判投诉建议）、edge-01（GT 其他咨询，判退款退货）、edge-04（GT 退款退货，判商品质量）；次要诉求缺失 2 条：secondary 分别为「物流延迟」「无」，GT 要「商品质量」「退款退货」。错法归因：情绪词掩盖诉求（adv-01）、6 字短文本无特征（edge-01）、否定句（adv-02）、成因与动作混淆（edge-04）。三轮 ticket-knn 均为 14/20，极差 0。

#### 结论 3：类别体系把「诉求动作」与「问题成因」混在一层，靠 secondary 字段打补丁

标签集本身有结构问题：同一个工单可以既有诉求动作（换货/退款）又有问题成因（商品质量/物流），二者被并列成一级类别，只能靠 secondary 字段补。判定口径不写死时，同一答案可被判成不同类别。

证据：D7c-1 已把口径明确为「按核心诉求动作」，并给 adv-02 补了次要诉求=商品质量（docs/PROGRESS.md:35）；adv-02（耳机无声要换货）是典型——核心动作是换货、成因是商品质量，若按成因判则归入商品质量，与按动作判的结果不同。

#### 结论 4：成本差两个数量级

LLM 每轮 20 次调用折算约 $0.004，三轮合计 ≈$0.0119；kNN 零模型调用、$0，延迟 1.4–2.1 秒 vs LLM 的秒级单条延迟。对「短输入、标签集固定」的分类任务，kNN 的 70% 配零成本适合做兜底或影子流量。

证据：report/d7-baseline.md 成本栏，LLM 60 次调用 ≈$0.0119（按 config/pricing.yaml 网关标价 in 0.15 / out 0.6 USD 每 1M token 折算）；kNN 总延迟 1.4–2.1 秒、成本 $0。

### 未查清 / 待复核

- LLM 20/20 是真能力还是样本太软：当前 20 条 test 无一落入更细的标签边界，需补多意图样本（一单多诉求、跨类别）才能验证。状态：待复核，不作能力结论。
- kNN 的 70% 是否受近邻密度影响：40 条 train 下 BM25 top-5 的近邻质量未测，可做 train 20/40/60 的规模曲线确认准确率随检索库增长的变化。状态：待查。

### 可复现性说明

本章所有数字来自 promptfoo 0.126.0 + Node 26.12.1，若要复现须锁定同版本。

---

## 9. 失败归因 · 发票信息提取（D8）

### 口径

20 样本（10 clean / 5 edge / 5 adversarial，samples/invoice/）× 2 路线（invoice-raw 直接从 OCR 文本抽取 / invoice-clean 先跑正则清洗 `clean_ocr` 再抽取）× repeat 3 = 120 case/轮，三轮共 360 case；每个 case 11 条断言（断言类型含 8 个字段的比对、金额容差、名称归一化、冲突标记，见 D8b）。模型与参数同前：workbuddy/deepseek-v4.1-flash（config/pricing.yaml）、temperature 0、reasoning.effort=none；通过口径沿用第一章 §1，一个 case 全部断言通过才算通过。

**文本化适配说明**：本场景没有真实发票图像与 OCR 引擎，样本是「OCR 文本 + 噪声」的文本化适配（PLAN 原定多模态方案，偏离已记录于 docs/PROGRESS.md:38）。因此本章验证的是「从 OCR 文本里抽取与校验」的能力，不构成对多模态识别能力的验证；任何引用本章数字的地方都须一并说明这一点。

### 路线 × 三轮

| 路线 | 实现 | r1 | r2 | r3 | 合计 | 均值 | 极差 | 定档 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| invoice-raw | 直接从 OCR 文本抽取 | 18/20 | 19/20 | 19/20 | 56/60（93.3%） | 18.67 | 1 | 高（PLAN 10.6） |
| invoice-clean | `clean_ocr` 正则清洗后抽取 | 19/20 | 18/20 | 18/20 | 55/60（91.7%） | 18.33 | 1 | 高（PLAN 10.6） |

来源：report/d8-baseline-r1.json、report/d8-baseline-r2.json、report/d8-baseline-r3.json、report/d8-baseline.md。

失败共 9 个 case-run，去重后只有 4 个 (样本, 路线) 组合：adv-01/raw 3 次、adv-05/raw 1 次、adv-01/clean 3 次、adv-05/clean 2 次。

### 字段级准确率（三轮合并，每格 /60）

| 字段 | invoice-raw | invoice-clean | 说明 |
| --- | ---: | ---: | --- |
| invoice_no | 60/60（100%） | 60/60（100%） | — |
| issue_date | 60/60（100%） | 60/60（100%） | — |
| seller | 60/60（100%） | 60/60（100%） | — |
| buyer | 60/60（100%） | 60/60（100%） | — |
| amount_excl_tax | 60/60（100%） | 60/60（100%） | — |
| total | 60/60（100%） | 60/60（100%） | — |
| items 项数 | 60/60（100%） | 60/60（100%） | — |
| tax | 57/60（95.0%） | 57/60（95.0%） | 6 次失败（两路线各 3 次）全部来自 adversarial-01 |

除 adv-01 / adv-05 之外的 18 条样本，两条路线 × 三轮 × 8 字段全部 100%。

### 冲突标记

| 样本 | 期望 | invoice-raw | invoice-clean | 说明 |
| --- | --- | ---: | ---: | --- |
| adversarial-01 | conflict=true | 3/3 | 3/3 | 数字冲突（OCR 错值 708 vs 6000+780=6780），两路线均命中 |
| adversarial-05 | conflict=true | 2/3 | 1/3 | 大写/小写金额不一致，漏检率 33%–67% |
| 其余 18 条 | conflict=false | 54/54 正确 | 54/54 正确 | 误报 0 |

### 结论

#### 结论 1：抽取类任务在字段层面已饱和，case 通过率的差异不足以判定路线优劣

18/20 条样本在两条路线上 8 个字段全部正确；93.3% 与 91.7% 的差距只由 1–2 个 case-run 决定，落在极差（均为 1）之内，不足以支撑「raw 优于 clean」或反之。

证据：本章字段级表——除 tax 外 7 个字段两路线均 60/60；9 个失败 case-run 去重后只有 4 个 (样本, 路线) 组合，全部集中在 adv-01 与 adv-05；report/d8-baseline.md 表 1/表 2/表 3。

#### 结论 2：唯一稳定失败是「数值自洽」而非「字段定位」

adv-01 的税额被 OCR 认错一位，模型六次（2 路线 × 3 轮）全部照抄错值 708，没有用「不含税 6000 + 税额 780 = 合计 6780」这条恒等式反推。字段都找对了，错在没有对数值做一致性检查。

证据：本章字段级表 tax 行 57/60，6 次失败全部为 adversarial-01；同一条样本的 invoice_no / issue_date / seller / buyer / amount_excl_tax / total / items 项数 均为 60/60。

#### 结论 3：确定性清洗救不了语义错误

invoice-clean 在 adv-01 上同样 3/3 失败。`clean_ocr` 只做字符级归一（全角转半角、发票号合龙、去竖线），不做算术校验，因此对「数字本身错了」这类语义错误没有作用；它反而比 raw 多失败 1 个 case-run（adv-05 上 clean 1/3 vs raw 2/3）。

证据：本章路线×三轮表——clean 55/60 对 raw 56/60；9 个失败 case-run 中 adv-01/clean 3 次、adv-05/clean 2 次，adv-01/raw 3 次、adv-05/raw 1 次；`clean_ocr` 的规则范围仅限字符级归一（全角转半角、发票号合龙、去竖线）。

#### 结论 4：冲突标记能力不均衡——「跨表示比对」比「算术比对」难

同一类「输入里两处信息对不上」的题，adv-01（数字之间的算术冲突）两路线 3/3 全中；adv-05（大写金额与小写金额不一致）raw 只中 2/3、clean 只中 1/3。说明模型更容易发现数值恒等式被破坏，而不容易主动把中文大写金额换算成数字再比对。

证据：本章冲突标记表——adv-01 raw 3/3、clean 3/3；adv-05 raw 2/3、clean 1/3；其余 18 条样本 conflict=false 判定 54/54 正确、误报 0。

### 未查清 / 待复核

- 名称归一化用的是「包含匹配」：adv-02 的销方 / 购方名称若被互换，仍会通过。这是已知的假阳风险，尚未加「销方与购方不得互换」的约束，也未补交换名称的对抗样本。状态：待复核。
- `clean_ocr` 的发票号合龙规则锚定「恰好 8 位」、遮挡只认连续 `#`，这两条是对 edge-02 / edge-05 量身定制的，换一批发票格式能否泛化未验证。状态：待查。
- 文本化适配不代表图像识别能力：本章全部结论只覆盖「OCR 文本 → 结构化字段」这一段，真实场景中的版面还原、印章遮挡、手写体识别均未涉及。状态：不构成能力结论，引用时须注明。

### 可复现性说明

本章所有数字来自 promptfoo 0.126.0 + Node 26.12.1，若要复现须锁定同版本。

## 10. 失败归因 · 周报生成（D9）

### 口径

20 条样本（10 clean / 5 adversarial / 5 edge）× 2 条路线 × repeat 3 = 120 个 case-run。每条 test 7 条断言（adv-05 多一条「数字」，8 条），故每条路线每轮 141 条断言、三轮共 846 条。

两条路线：`weekly-fill` 单段式（prompts/weekly_a.txt + routes/weekly_a.py，一次生成四分区），`weekly-digest` 两段式（weekly_b.txt + weekly_b.py，先抽事实清单再组织）。

v1 作废：首版 GT 的必提项写成关键词长句，第二段提示词又要求模型复述抽取规则，导致模型把规则写进正文——fill 6/20、digest 0/20。该批数字不再引用。

v2 重判：三次跑批完成后统一用当前 `tests/weekly.yaml` 离线重判（不重新调用模型），脚本 `tools/regrade_weekly.py`，逐断言结果在 `report/d9-regrade.json`。三份 json 内嵌的 `testCase.assert` 显示，clean-03 的必提项在 r1 中仍是「回归测试」、在 r2/r3 中已是「回归」——即 GT 修正发生在 r1 之后、r2 之前，并非 r2/r3 之后。因此重判只翻转 1 条：r1 / weekly-digest / clean-03 / 必提，fail→pass；其余 845/846 条断言与 promptfoo 原始结果逐条一致，非 clean-03 的 diff 为空，意外翻转 0 条。

### 表 1：路线 × 三轮 × 两口径

| 路线 | 口径 | r1 | r2 | r3 | 均值 | 极差 | 定档 |
|---|---|---:|---:|---:|---:|---:|---|
| weekly-fill | 原判 | 12/20 | 14/20 | 15/20 | 13.67 | 3 | 中 |
| weekly-fill | 重判 | 12/20 | 14/20 | 15/20 | 13.67 | 3 | 中 |
| weekly-digest | 原判 | 17/20 | 17/20 | 17/20 | 17.00 | 0 | 高 |
| weekly-digest | 重判 | 18/20 | 17/20 | 17/20 | 17.33 | 1 | 高 |
| 合计 | 原判 | 29/40 | 31/40 | 32/40 | 30.67 | 3 | — |
| 合计 | 重判 | 30/40 | 31/40 | 32/40 | 31.00 | 2 | — |

重判后整体 93/120。digest 极差 1，仍满足 PLAN 10.6 的 ≤2。

### 表 2：失败按断言类别（重判口径）

「级联」指该 case 的 JSON 解析失败后，后续断言一并判负的实例；「真实」为扣除级联后的失败数。

| 断言类别 | fill 实例 | 其中级联 | fill 真实 | digest 实例 | 其中级联 | digest 真实 |
|---|---:|---:|---:|---:|---:|---:|
| is-json | 2 | 0 | 2 | 0 | 0 | 0 |
| 结构（四分区） | 2 | 2 | 0 | 0 | 0 | 0 |
| 必提关键词 | 2 | 2 | 0 | 2 | 0 | 2 |
| 归属（事实来源） | 2 | 2 | 0 | 0 | 0 | 0 |
| 禁含词 | 2 | 2 | 0 | 0 | 0 | 0 |
| 冲突标记 | 7 | 2 | 5 | 0 | 0 | 0 |
| 字数 | 15 | 2 | 13 | 6 | 0 | 6 |
| 数字 | 1 | 1 | 0 | 0 | 0 | 0 |
| 合计 | 33 | 13 | 20 | 8 | 0 | 8 |

失败 case 数：fill 19/60（含 2 个截断 case），digest 8/60。digest 的 2 条必提失败均为 edge-01；6 条字数失败为 edge-02 ×3（42/46/46 字）、edge-01 ×1（66 字）、edge-05 ×1（46 字）、adv-03 ×1（82 字），方向全部是低于下限 90 字。

### 表 3：篇幅分布与同输入极差

| 路线 | r1（n/最小/中位/最大） | r2 | r3 | 全局有效范围 |
|---|---|---|---|---|
| weekly-fill | 20 / 39 / 203.5 / 329 | 20 / 68 / 227.5 / 332 | 18 / 51 / 218 / 323 | 39–332 |
| weekly-digest | 20 / 42 / 104.5 / 137 | 20 / 46 / 104 / 125 | 20 / 46 / 106 / 151 | 42–151 |

r3 fill 的 n=18，是因为 adv-02、adv-05 两条输出被截断、无法解析。

| 路线 | n | 同输入三次极差 均值 | 中位 | 最大 |
|---|---:|---:|---:|---:|
| weekly-fill | 20 | 151.1 | 158.5 | 267 |
| weekly-digest | 20 | 15.6 | 10.5 | 54 |

### 表 4：编造率

| 路线 | 可解析输出 | 禁含词命中 | 命中率 |
|---|---:|---:|---:|
| weekly-fill | 58 | 0 | 0 |
| weekly-digest | 60 | 0 | 0 |
| 合计 | 118 | 0 | 0 |

### 结论

#### 结论 1：单段式的主要失败模式是「篇幅失控」，不是「内容错」

20 条真实失败中 13 条是字数不达标（占 65%）；同一输入三次输出在 39–332 字之间摆动，最短的输出只剩一句话，最长的超出上限近一倍。结构、归属、必提、禁含四类在扣掉级联后均为 0 失败——内容该有的都有，问题出在「写多长」。

证据：表 2 fill「字数」真实 13 / 合计 20；表 3 fill 全局 39–332、同输入极差均值 151.1 字；r1 edge-03 三次输出分别为 39 / 182 / 306 字。

#### 结论 2：两段式把「写什么」和「写多长」拆开后变稳

digest 三轮 18/17/17（均值 17.33、极差 1；原判 17/17/17、极差 0），同输入三次篇幅极差均值 15.6 字，是 fill 的 1/10。先产出事实清单相当于先固定「写什么」，第二段只负责组织，长度不再随材料长度漂移。

证据：表 1 digest 行；表 3 同输入极差 15.6 vs 151.1；digest 60 条输出全部落在 42–151 字，无一条越界。

#### 结论 3：冲突识别是单段式的第二类系统性失败

fill 有 5 次把「待验证 / 观察中」误报为冲突，digest 一次都没有。clean-10 与 edge-05 的材料里只有「指标待观察」「口径待确认」这类不确定性表述，并不构成两处信息互相矛盾；单段式在「必须给出 conflicts」的压力下倾向于把它们当成矛盾交差，两段式因为先列事实、冲突从事实比对中产生，误报被结构挡掉。

证据：表 2「冲突标记」fill 真实 5、digest 0；5 次分布为 clean-10 ×2、edge-05 ×3；digest 三轮 60 个 case 的冲突断言全部通过（非冲突样本为空数组、edge-01 非空）。

#### 结论 4：编造率在本批样本上无区分度

两条路线 118 条可解析输出中，禁含词命中 0 次（0/118）。这说明「只用材料」这条约束在给出明确清单的结构化输出里天然容易守；同时也说明埋的 5 条编造陷阱太难触发，本批数据不能用来区分两条路线的编造倾向，更不能写成「零编造」。

证据：表 4；5 条陷阱样本（adv-01/02/03/04/05）在 6 轮中均未出现禁含词；陷阱的诱饵是「材料里没有但常识上合理」的数字，模型在要求逐条归属的输出格式下没有补写动机。

#### 结论 5：2 次 JSON 截断属网关侧，本轮无法归因

r3 fill 的 adv-02 输出只剩 `{"`（`Unterminated string in JSON at position 2`），adv-05 在 position 363 处截断（`Unterminated string in JSON at position 363`）。两次都发生在同一轮、同一路线，且输出在截断点前语法完整，符合流式响应被提前关闭的特征；本地重放同一 prompt 未复现。

证据：report/d9-baseline-r3.json 两条 gradingResult 的 error 字段；同合同场景的 730/741 字符截断；表 2 is-json 真实 2。

### 未查清 / 待复核

- JSON 截断根因：与合同场景同源，怀疑网关侧流式连接提前关闭，但两次都没有留下 request-id，无法与服务端日志对齐。状态：待查（已单独立项）。
- conflicts 判定缺少真正矛盾的样本：20 条里只有 edge-01 一条 `conflicts_required=true`，clean-10 与 edge-05 只是「不确定」而非「互相矛盾」。需要补 5 条材料内含明确冲突的样本，才能验证 digest 的 0 误报是真能力还是没遇到题。状态：待复核。
- 必提关键词的同义覆盖靠人工补：clean-03 的「回归测试→回归」已修，edge-01 的「复现中」仍未覆盖「正在复现 / 复现中」等等价表述，2 次必提失败即来自此处。状态：待查（下一轮改 GT 生成规则）。

### 可复现性说明

本章所有数字来自 promptfoo 0.126.0 + Node 26.12.1；三次跑批的原始输出在 `report/d9-baseline-r{1,2,3}.json`，统一离线重判由 `tools/regrade_weekly.py` 完成，逐断言结果在 `report/d9-regrade.json`，重判不调用模型。

## 11. 失败归因 · 简历初筛（D10）

### 口径

21 条样本 × 2 条路线 × repeat 3 = 126 个 case-run/轮。每条路线每轮 136 条断言、三轮 408 条。7 类断言：is-json / 结构 / decision / 必中 / 否决 / 风险 / 分数自洽。

「必中」原先对 21 条样本全部生成，其中 11 条 GT 进面=否 的样本「必中」写的是缺席描述（如「无LLM项目」），断言必然判错；已改为**只对 10 条 GT 进面=是 的样本生成**（clean-01~05、edge-01、edge-03、edge-04、edge-05-v1/v2），故必中每轮 30 条、三轮 90 条。进面=否 的 11 条由 decision + 否决两条断言覆盖。

两条路线：`resume-direct`（prompts/resume_a.txt + routes/resume_a.py，JD+简历一次给模型直出契约）、`resume-rubric`（resume_b.txt + resume_b.py，JD 拆清单后逐项判定再映射契约）。

**简历全部为虚构**，21 条按判据反向构造（大厂但无 LLM、关键词堆砌、时间造假、夸大各成典型）；21 条共用同一份 JD。模型 workbuddy/deepseek-v4.1-flash，temperature 0，max_tokens 8000。

### 表 1：路线 × 三轮

| 路线 | r1 | r2 | r3 | 均值 | 极差 | 定档 |
|---|---:|---:|---:|---:|---:|---|
| resume-direct | 19/21 | 21/21 | 20/21 | 20.00/21（60/63，95.2%） | 2 | 高 |
| resume-rubric | 19/21 | 19/21 | 19/21 | 19.00/21（57/63，90.5%） | 0 | 高 |

按 PLAN 10.6 两条路线都够「高」；但 21 条 < eval-protocol 检查单第 7 条的 ≥30 条下限，按协议只能记初测。

### 表 2：decision 混淆矩阵

三轮逐轮完全一致，每格 = 21 条 × 3 轮 = 63。

resume-direct：

| | 模型判进面 | 模型判不进面 |
|---|---:|---:|
| **GT 进面（10 条/轮）** | 30 | 0 |
| **GT 不进面（11 条/轮）** | 0 | 33 |

resume-rubric：

| | 模型判进面 | 模型判不进面 |
|---|---:|---:|
| **GT 进面（10 条/轮）** | 30 | 0 |
| **GT 不进面（11 条/轮）** | 0 | 33 |

两路线漏筛 = 0、误杀 = 0；**126 次判定全部正确（126/126）**，四格全对。

### 表 3：失败按断言类别

| 断言类别 | resume-direct | resume-rubric |
|---|---:|---:|
| is-json | 0/63 | 0/63 |
| 结构 | 0/63 | 0/63 |
| decision | **0/63** | **0/63** |
| 必中 | 0/30 | 0/30 |
| 否决 | 1/63 | **6/63** |
| 风险 | 2/63 | 0/63 |
| 分数自洽 | 0/63 | 0/63 |
| 合计 | 3/408 | 6/408 |

9 个失败 case-run：direct 3（风险 ×2、否决 ×1）、rubric 6（否决 ×6）。其中 7 条（clean-09 共 4 次、edge-02 rubric 3 次）为 GT 与 prompt 契约的口径冲突——GT 把「硬性要求不达标」写进否决项，而 JD 的否决项只有「无任何 LLM 项目」「明显造假」两条；模型判不进面正确、理由写进 reason/risks、rejects 留空，符合契约。余下 2 条为 risks 字段取舍（direct/clean-06 r1 多填、direct/edge-02 r1 漏填）。

### 表 4：分数分布与贴边

| 路线 | 全体 min/中位/max | 进面 min/中位/max | 不进面 min/中位/max | 最小间隔 | 进面且 55–65 分条数 |
|---|---|---|---:|---:|
| resume-direct | 22 / 48 / 92 | 72 / 86 / 92 | 22 / 35 / 55 | 17 | 0 |
| resume-rubric | 15 / 45 / 90 | 76 / 88 / 90 | 15 / 35 / 50 | 26 | 0 |

「最小间隔」= 进面最低分 − 不进面最高分（direct 取最差的 r3=17，r1/r2 为 31；rubric 最差 r1=26，r2/r3 为 33）。两条路线都**没有**进面却贴 60 线的样本，离 60 线最近的两个反而是 GT 不进面：direct/adversarial-04 r3 = 55（时间造假）、rubric/edge-02 r1 = 50（大专）。分数-结论自洽断言 126/126 通过，无「进面却 <60」的硬矛盾。

### 结论

#### 结论 1：进面/不进面的判定在本样本集上饱和（126/126），失败全部来自辅助字段

两路线 × 三轮共 126 个 case，判错 0 次：GT 该进面的 10 条全判进面，该否的 11 条全判否，混淆矩阵四格无一错位。9 个失败 case-run 全部落在 risks / rejects 两个自由文本字段上，没有一个影响结论。

证据：表 2 两张混淆矩阵均为 30/0/0/33、漏筛 0 误杀 0；表 3 decision 0/63、必中 0/30、分数自洽 0/63；9 个失败 case-run 逐条为 direct/r1/clean-06（风险）、direct/r1/edge-02（风险）、direct/r3/clean-09（否决）、rubric 的 clean-09 ×3 与 edge-02 ×3（否决），见 report/d10-baseline.md §6 失败明细表。

#### 结论 2：两路线在决策上等价，rubric 的记分更稳（极差 0 对 2），代价是每 case 多一次调用

三轮 case 通过数的极差：rubric 19/19/19 = 0，direct 19/21/20 = 2。打分卡把「一次判断」变成逐项证据再映射结论，同一输入三次更容易落在同一档；但它每 case 两次调用（每轮 21 对 42 个请求），三轮 189 次调用、成本约为 direct 的 2.2 倍（≈$0.039 vs ≈$0.018），换来的决策准确率提升为 0。

证据：表 1 极差 0 vs 2；report/d10-baseline.md §7——direct 21 请求/轮、rubric 42 请求/轮，合计 63 vs 126 次，成本估算 ≈$0.018 vs ≈$0.039。

须同时注明的反证：极差只衡量「通过条数的波动」，不等于 rubric 的辅助字段更准——rubric 的否决断言失败 6/63，反高于 direct 的 1/63；只是这 6 条与 direct 的那 1 条同属 clean-09 / edge-02 的 GT 口径问题（表 3 下注），修 GT 前否决类通过率不能横向比较。

#### 结论 3：失败模式是「字段完备性」而非「字段正确性」

risks 的失败方向相反：direct/clean-06 r1 在 GT 风险=无 的情况下给出了两条风险（多写），direct/edge-02 r1 在 GT 要求提示人工复核时给了空数组（少写）。rejects 的失败则统一是空数组——理由写在 reason 里、与 GT 关键词没有共同词，或干脆没识别出学历不符。同一字段两个方向都错，说明模型对「什么算风险 / 什么算否决」没有稳定口径，而不是某个方向系统性偏差。

证据：report/d10-baseline.md §6 明细——clean-06 r1 输出 `risks=[未体现英文文档阅读能力, Python 仅脚本层面]`（GT=无）；edge-02 r1 输出 `risks=[]`（GT=建议人工复核）；clean-09 / edge-02 的 rejects 全部为 `[]` 且 reason 已写明不满足，措辞与 GT 无共同词。

#### 结论 4：该场景的数据是反向构造的，100% 不可外推到真实简历

21 条简历是按判据反向写的，对抗特征都摆在明面上（大厂背景但无 LLM 项目、关键词堆砌、时间线矛盾写得典型）；5 条 adversarial 的诱饵没骗过任何一条路线，混淆矩阵因而看不出两条路线的判别力差异。真实简历的模糊度、跨行业差异、造假隐蔽度都远高于此，本场景的 126/126 只能说明「这批构造样本上判定链路是通的」。

证据：report/d10-baseline.md §3 末段与 §8 限制 1/2——21 条 < PLAN 10.2 的 30 条下限，简历全虚构、诱饵强度未经真人筛选校准。

### 未查清 / 待复核

- 真实简历分布下的表现：需要真人简历，涉隐私，本轮不做，也没有可替代的公开标注集。状态：待查（本轮不计划）。
- risks/rejects 的枚举化改造未验证：若把 risks 改为枚举值（学历不符 / 无LLM项目 / 时间矛盾 / 夸大）、rejects 直接映射 JD 否决项，是否能消除本轮的 7 条 GT 口径冲突与 2 条 risks 取舍差异、以及枚举是否会漏掉真实风险，均未跑。状态：待复核。
- 打分卡的 `hard_items.evidence` 是模型自述的简历原文摘录，现有断言只校验字段存在与非空，**不校验摘录是否真的出现在简历里**。模型编造一段 evidence 不会被抓到。状态：待查。

### 可复现性说明

本章所有数字来自 promptfoo 0.126.0 + Node 26.12.1；三次跑批原始输出在 `report/d10-baseline-r{1,2,3}.json`，汇总与逐条失败明细见 `report/d10-baseline.md`。

## 12. 跨场景：评测口径与判据的影响（2026-11-28 统一口径重跑后）

本节不重跑评测，只把 D23/D24/D25 三次统一口径重跑与旧基线并排，回答一个问题：同一批样本换口径、换判据后，通过率会怎么动，哪些差异其实是测量方式造成的。三组对照的分母均为 30 条样本 × 2 条路线 × 3 轮 = 90 个 case-run。

### 12.1 reasoning 口径：一个字段写法让 8 个场景的可比性差点失效

网关探测（同一句问题，只改请求体）：

| 字段写法 | reasoning_tokens |
|---|---:|
| 仅嵌套 `"reasoning": {"effort": "none"}` | 271 |
| 嵌套 + 顶层 `"reasoning_effort": "none"` | 0 |
| 都不写 | 380 |

仓库实际情况：11 个 route 自建请求体；6 个 route `from <x>_a import chat` 复用；`ticket_b.py`、`kb_gold.py` 不调用模型。

因此「D14 只改了 11 个」不是漏改——那 6 个复用者自动跟随（冒烟实测 `reasoning_tokens` 全为 0）。

旧基线（合同 D12、表格/周报 D13）全部在「思考开启」下采集；D23/D24/D25 是这三组首次真正的「思考关闭」重跑。

证据：`docs/method-note-reasoning.md` §1 网关探测表、§2.1 的 11 处请求体清单与 6 个复用模块、§2.3 冒烟 `reasoning_tokens`；对应代码为 `routes/contract_a.py`、`routes/contract_b2.py`、`routes/invoice_a.py`、`routes/kb_a.py`、`routes/meeting_a.py`、`routes/resume_a.py`、`routes/sheet_a.py`、`routes/ticket_a.py`、`routes/weekly_a.py`、`routes/weekly_b.py`、`routes/meeting_b.py`；复用者为 `routes/contract_a2.py`、`routes/contract_b.py`、`routes/invoice_b.py`、`routes/kb_b.py`、`routes/resume_b.py`、`routes/sheet_b.py`；不调用模型的为 `routes/kb_gold.py`、`routes/ticket_b.py`。

### 12.2 换口径后三个场景的变化，方向不一致

| 场景 | 路线A 旧→新 | 路线B 旧→新 |
|---|---|---|
| 合同（d12→d23） | 96.7% → 96.7%（0） | 70.0% → 78.9%（+8.9） |
| 表格（d13→d24） | 97.8% → 97.8%（0） | 94.4% → 90.0%（−4.4） |
| 周报（d13→d25） | 71.1% → 26.7%（−44.4） | 86.7% → 35.6%（−51.1） |

路线对应：合同 A/B = 单段式/两段式，表格 A/B = 直读/定规则再执行，周报 A/B = fill/digest。

- **A 路线在合同、表格上对 reasoning 开关完全不敏感（都是 0 变化），在周报上则同样剧烈下降（−44.4）；不能按路线一概而论。**
- **B 路线在合同、表格上敏感但方向不一致**（合同变好、表格变差）；合同 B 的极差是 3（22–25），差异落在噪声内，不能写成「思考有害」。
- 周报两条路线都剧烈变化，机制见 12.3，不能并进「路线差异」里读。

证据：合同旧基线见 `report/d12-baseline.md` 与 `report/d12-baseline-r{1,2,3}.json`（route-a 29/29/29、route-b 20/22/21），新口径见 `report/d23-contract-r{1,2,3}.json`（route-b 25/24/22）；表格旧基线见 `report/d13-sheet.md` §2 与 `report/d13-sheet-r{1,2,3}.json`，新口径见 `report/d24-sheet-r{1,2,3}.json`；周报旧基线见 `report/d13-weekly.md` §2 与 `report/d13-weekly-r{1,2,3}.json`，新口径见 `report/d25-weekly-r{1,2,3}.json`；新口径汇总同步于 `docs/decision-table.md`。

### 12.3 周报：通过率的主因是「篇幅下限」，不是内容质量

| | 中位汉字数 | 不足 90 字下限的条数（/90） |
|---|---:|---:|
| 思考开 · digest | 104 | 7 |
| 思考关 · digest | 82 | 56 |
| 思考开 · fill | 226 | 16 |
| 思考关 · fill | 78 | 63 |

- 关掉 reasoning 后输出长度明显缩短（fill 从 226 降到 78），大批落到 100 字（±10%）下限之下。
- r1 的失败断言里 fill 23 条中 22 条、digest 17 条中 17 条都是「字符数不在 [90, 375]」。
- 结论：**周报场景在短输出模式下不可用**；同时说明该场景的通过率主要度量「篇幅是否达标」，不是「内容对不对」。引用 26.7% / 35.6% 时必须同时给出这条机制。

证据：思考开一侧见 `report/d13-weekly.md` §8（逐轮中位表：fill 216.5–223.5、digest 102–106；表内 104/226 为 90 个 case-run 合并后的中位数；字数失败 fill 16 次、digest 7 次）与 `report/d13-weekly-r{1,2,3}.json`；思考关一侧见 `report/d25-logs/summary.md`（r1 失败清单逐条标注「四分区中文字符数 … 不在 [90, 375]」）、`report/d25-logs/analyze.js` 与 `report/d25-weekly-r{1,2,3}.json`。

### 12.4 判据主导的四个实例（每条都要写清是「判据问题」还是「模型问题」）

四个判据主导的场景是会议、表格、发票、简历；表格占三行（两处判据/口径问题、一处提示词覆盖缺口），合同一行作为模型侧反例。

| 场景 | 现象 | 归因 |
|---|---|---|
| 会议 | route-b 全部失分只有两类：`action_items` 条数 ≠ GT 单值（38 次）、`evidence_quote` < 8 字（15 次）；责任人错、必含项漏、结构崩坏各 0 次 | 判据问题（单值 GT + 引文长度下限） |
| 表格 | `clean-10` 输出在 2062 / 2128 字符处 JSON 断裂；`edge-03` 的 `<br>`→空格规则只写在 `prompts/sheet_a.txt:20`，`prompts/sheet_b.txt` 没有 | 基础设施 + 提示词不对称 |
| 表格 | `edge-06` 三处日期是 Excel 序列号 46030/46035/46040（换算即 2026-01-08/13/18），两个提示词都没写序列号转换规则 | 提示词覆盖缺口（route-a 靠常识兜住，route-b 规则驱动漏掉） |
| 发票 | `adv-02` GT 要求「不应标冲突」，但样本里销方「云启科技（武汉）」与购方「云启科技（武汉）有限公司」是近似同一主体 | GT 设计缺陷 |
| 简历 | rubric 路线在老 21 条上 90%，新 9 条上 33–44%；失败含「判断对了但 `rejects` 为空」 | 混合：字段路由（判据）+ 边界判断（模型） |
| 合同 | `adversarial-01`（自动续期 / 15% 单方调价 / 供应商所在地管辖）跨六次跑批零次判出 high | 模型稳定盲区（唯一一条） |

证据：会议见 `report/d14-meeting.md` §4 失败断言分类表与 `tests/meeting.yaml`；表格三行见 `report/d13-sheet.md` §5 失败明细、§7 新样本专项与 §9 已知缺陷，`prompts/sheet_a.txt:20`、`prompts/sheet_b.txt` 与 `report/d24-sheet-r{1,2,3}.json`，`edge-06` 的序列号原文见 `samples/sheet/edge-06.md`；发票见 `samples/invoice/test/adversarial-02.md` 首行 GT 与 `report/d21-invoice-r{1,2,3}.json`；简历见 `report/d10-baseline.md` §6/§8 与 `report/d22-resume-r{1,2,3}.json`；合同见 `report/d12-baseline.md` §5.3 与 `report/d23-contract-r{1,2,3}.json`。

### 12.5 三条要写进任何对外材料的判断

1. 定档（PLAN §10.6 按极差）只描述稳定性，不描述质量——周报-fill 极差 2 落「高」，但通过率 26.7%，属于「稳定地差」。
2. 唯一满分场景（工单 90/90）说明判据太软，不能当作能力证据。
3. 全部 8 个场景里，**被判错的原因中「判据/GT」与「模型」两类都大量存在**，任何百分比在引用时必须带归因。

证据：`docs/decision-table.md` 的「档位怎么读」与周报、工单两行；工单 90/90 见 `report/d19-ticket-r{1,2,3}.json`；逐场景归因见本章 §12.2–§12.4。

## 13. 样本量敏感性：30 条 vs 50 条把哪些结论推翻了

### 13.1 同一路线换样本量的变化

| 场景·路线 | 30 条：通过率 / 极差 | 50 条：通过率 / 极差 |
|---|---|---|
| 合同 A | 96.7% / 0 | 94.7% / 4 |
| 合同 B | 78.9% / 3 | 72.7% / 6 |
| 会议 A | 96.7% / 0 | 96.7% / 1 |
| 会议 B | 46.7% / 3 | 56.7% / 4 |
| 表格 A | 97.8% / 1 | 96.0% / 2 |
| 表格 B | 90.0% / 0 | 82.7% / 1 |
| 知识库 full | 94.4% / 1 | 86.7% / 3 |
| 知识库 rag | 88.9% / 1 | 80.7% / 3 |
| 工单 llm | 100% / 0 | 100% / 0 |
| 工单 knn | 56.7% / 0 | 62.0% / 0 |
| 发票 raw | 84.4% / 1 | 86.7% / 1 |
| 发票 clean | 88.9% / 1 | 87.3% / 3 |
| 周报 fill | 26.7% / 2 | 56.7% / 3 |
| 周报 digest | 35.6% / 4 | 74.7% / 5 |
| 简历 direct | 91.1% / 3 | 92.0% / 2 |
| 简历 rubric | 76.7% / 3 | 76.7% / 2 |

### 13.2 被推翻的三条结论

1. **合同单段式「极差 0、可信度高」→「极差 4、档位中」。** 30 条时三轮 29/29/29，极差 0；50 条时 49/45/48，极差 4，档位降为「中」。→ **极差 0 是小样本假象**，30 条样本下不要声明「稳定」。证据：旧基线 `report/d23-contract-r{1,2,3}.json`，新基线 `report/d38-contract-r{1,2,3}.json`，档位见 `docs/decision-table.md`。

2. **发票「先正则清洗更好（clean 反超 4.4 点）」→ 两条路线打平。** 50 条时 86.7% vs 87.3%，差值 −0.6，落在噪声内。→ **差值 5 点以内不能据此选型**。证据：`report/d43-invoice-r{1,2,3}.json`。

3. **周报「两段式明显优于单段（+15.6）」→ 差距仍在，但归因变了。** 加篇幅约束后 30 条变成 +2.2；50 条时 digest 74.7% vs fill 56.7%（+18.0），但极差 5 vs 3，且新样本上 fill 只有 36.7%。→ **这个差距真实存在，但主因是篇幅控制，不是「先抽再写」**。证据：`report/d44-weekly-r{1,2,3}.json`，判据说明见 `docs/decision-table.md`。

### 13.3 新样本偏差（不均匀，必须逐场景看）

知识库、工单为老 20 条 + 新 30 条，其余六个场景为老 30 条 + 新 20 条；下表两列均为「老 → 新」。

| 场景 | A 老→新 | B 老→新 | 结论 |
|---|---|---|---|
| 合同 | 95.6%→93.3% | 71.1%→75.0% | 混合，偏差小 |
| 会议 | 94.4%→100% | 46.7%→71.7% | **B 偏乐观**（新样本明显更易） |
| 表格 | 94.4%→98.3% | 87.8%→75.0% | 混合（新样本对 B 更难） |
| 知识库 | 95.0%→81.1% | 85.0%→77.8% | 偏保守（老20/新30 划分） |
| 工单 | 100%→100% | 70.0%→56.7% | kNN 偏乐观（老20/新30） |
| 发票 | 83.3%→91.7% | 85.6%→90.0% | 偏乐观 |
| 周报 | 70.0%→36.7% | 82.2%→63.3% | 明显偏保守 |
| 简历 | 94.4%→88.3% | 77.8%→75.0% | 略偏保守 |

**「扩样本使数字更可信」只在「波动变小」这个意义上成立；难度是否对齐，必须逐场景核算老/新通过率差，不能默认。** 会议 B 新样本偏乐观 25.0 点、周报 A 偏保守 33.3 点，两个方向都足以改写跨样本结论。

### 13.4 新增的四个失败模式（本轮埋点与新样本暴露）

1. **合同 max_tokens 打满**：344 次 contract_a 调用中 1 次 `finish_reason=length`，`completion_tokens=8000`（顶格），输出 15,217 字符 → 长合同场景需要把上限提到 16000。证据：`$LOCALAPPDATA/Temp/decide-kit-llm.jsonl`。
2. **周报冲突误报**：r1 fill 失败断言里 18 次是「本样本无冲突，要求为空数组，实际 1 条」，集中在 adv-03/04/06/09 —— 模型把「计划 vs 完成」「上周 vs 本周」这类分类问题当成材料矛盾。判据定义（conflict = 事实互相矛盾）需要在提示词里写死。
3. **发票冲突漏报**：r3 两路线各 5 次「应标记冲突但 conflict=false」，占该场景全部失败的七成。
4. **表格规则覆盖面**：route-b（定规则再执行）在新 edge 的「约数金额『约 1200』」「只有年月的日期」「1.2万 与 12000 混用」上全挂，route-a 靠模型常识兜住。**规则驱动路线的能力上限 = 提示词里列举的规则条数。**
