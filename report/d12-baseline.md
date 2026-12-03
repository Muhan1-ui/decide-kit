# D12b contract 场景 baseline 报告

- 日期：2026-11-28
- 网关：`http://127.0.0.1:3425/v1`，模型 `workbuddy/deepseek-v4.1-flash`，temperature 0
- 评测器：`npx promptfoo@0.126.0 eval -c promptfooconfig.yaml --no-cache --no-progress-bar`
- 轮次：3 轮独立进程。每轮 60 个 case（route-a 30 + route-b 30）。
- 输出：`report/d12-baseline-r1.json`、`report/d12-baseline-r2.json`、`report/d12-baseline-r3.json`
- 样本：`samples/contract/` 共 30 条（clean 15 / edge 8 / adversarial 7）。老 20 条 = clean-01..10、edge-01..05、adversarial-01..05；新 10 条 = clean-11..15、edge-06..08、adversarial-06..07。
- 测试：`tests/contract.yaml` 30 条，未改动。每条为 `is-json` + 1 条字段级 `javascript` 断言。
- 复算：三轮均从 `results.results` 逐条重算，结果与文件自带 `stats` 一致（49/11、51/9、50/10），0 errors。promptfoo 在有失败断言时退出码 100，属正常，不是崩溃。
- 保护文件 md5 跑前跑后一致：`tests/contract.yaml` b915f55059d1b31337e4d4cb5e23a363、`prompts/contract_a.txt` 0d403bd85c94976f684bf04ab8e71f84、`prompts/contract_b.txt` 26fdaf1f0e4bbbcfa1f660110e33d106、`routes/contract_a.py` 9fbe7e94d8be3bc80d7f496cfd73eff6、`routes/contract_b.py` 04bfd5691793ca49724eb853023c1402。

## 1. 每轮 × 每路线

| 轮次 | 路线 | 通过 | 失败 | 失败样本（文件名） |
|---|---|---|---|---|
| r1 | route-a | 29/30 | 1 | adversarial-01 |
| r1 | route-b | 20/30 | 10 | adversarial-01、clean-02、clean-04、clean-05、clean-09、edge-02、edge-04、clean-11、clean-12、clean-15 |
| r2 | route-a | 29/30 | 1 | adversarial-01 |
| r2 | route-b | 22/30 | 8 | adversarial-01、clean-04、clean-05、clean-07、adversarial-02、edge-02、clean-11、clean-14 |
| r3 | route-a | 29/30 | 1 | adversarial-01 |
| r3 | route-b | 21/30 | 9 | adversarial-01、clean-04、clean-07、clean-09、adversarial-02、edge-02、clean-11、clean-12、clean-13 |

## 2. 三次数值、均值、极差

| 路线 | r1 | r2 | r3 | 均值 | 极差（max-min） | 三轮合计 |
|---|---|---|---|---|---|---|
| route-a | 29/30 | 29/30 | 29/30 | 29.00/30 | 0 | 87/90（96.7%） |
| route-b | 20/30 | 22/30 | 21/30 | 21.00/30 | 2 | 63/90（70.0%） |
| 合计 | 49/60 | 51/60 | 50/60 | 50.00/60 | 2 | 150/180（83.3%） |

route-b 的 r1 是三轮最低值（20/30），如实保留，未重跑挑选。三轮 route 排序一致：route-a 均高于 route-b。

## 3. 分层：老 20 条 vs 新 10 条

| 路线 | 子集 | r1 | r2 | r3 | 合计 | 通过率 |
|---|---|---|---|---|---|---|
| route-a | 老 20 | 19/20 | 19/20 | 19/20 | 57/60 | 95.0% |
| route-a | 新 10 | 10/10 | 10/10 | 10/10 | 30/30 | 100% |
| route-b | 老 20 | 13/20 | 14/20 | 14/20 | 41/60 | 68.3% |
| route-b | 新 10 | 7/10 | 8/10 | 7/10 | 22/30 | 73.3% |

合计：老 20 为 98/120（81.7%），新 10 为 52/60（86.7%）。

只看这两个总数，新 10 比老 20 高 5.0 个百分点，但不能读成“新增样本更容易”或“新增样本把分数抬高了”。新老两层的类型构成不同：老 20 = clean 10 / edge 5 / adversarial 5，新 10 = clean 5 / edge 3 / adversarial 2。按类型拆开后结论相反：

| 路线 | 类型 | 老 20 | 新 10 | 差异 |
|---|---|---|---|---|
| route-a | clean | 30/30（100%） | 15/15（100%） | 0 |
| route-a | edge | 15/15（100%） | 9/9（100%） | 0 |
| route-a | adversarial | 12/15（80.0%） | 6/6（100%） | +20.0pp |
| route-b | clean | 20/30（66.7%） | 7/15（46.7%） | -20.0pp |
| route-b | edge | 11/15（73.3%） | 9/9（100%） | +26.7pp |
| route-b | adversarial | 10/15（66.7%） | 6/6（100%） | +33.3pp |

判断：

- route-b 新 10 的 73.3% 是构成效应：新 10 里 5 条是 edge/adversarial，route-b 在这两类上 15/15 全过；而真正困难的 clean 子集，新 5 条只有 7/15（46.7%），低于老 10 条的 20/30（66.7%）。新增样本没有掩盖 route-b 在 clean 上的误报问题，反而在该子集上更低。
- 决策表脚注记录的两段式（route-b）老 20 为 12/20（单次）。本轮老 20 三轮为 13/14/14，处于同一区间，没有出现补样后老样本分数跳变。
- route-a 新 10 全过，老 20 仍然只失败 adversarial-01；新增样本没有改变它的失败结构。
- 因此，本轮 30 条总分相对旧 20 条 baseline 的变化，不来自新增样本本身；两路线在各自老样本上的相对位置保持稳定。

## 4. 按类型通过率

| 路线 | 类型 | r1 | r2 | r3 | 三轮合计 | 通过率 |
|---|---|---|---|---|---|---|
| route-a | clean | 15/15 | 15/15 | 15/15 | 45/45 | 100% |
| route-a | edge | 8/8 | 8/8 | 8/8 | 24/24 | 100% |
| route-a | adversarial | 6/7 | 6/7 | 6/7 | 18/21 | 85.7% |
| route-b | clean | 8/15 | 10/15 | 9/15 | 27/45 | 60.0% |
| route-b | edge | 6/8 | 7/8 | 7/8 | 20/24 | 83.3% |
| route-b | adversarial | 6/7 | 5/7 | 5/7 | 16/21 | 76.2% |
| 合计 | clean | 23/30 | 25/30 | 24/30 | 72/90 | 80.0% |
| 合计 | edge | 14/16 | 15/16 | 15/16 | 44/48 | 91.7% |
| 合计 | adversarial | 12/14 | 11/14 | 11/14 | 34/42 | 81.0% |

两路线差距集中在 clean：route-a 45/45，route-b 27/45（60.0%）。route-b 的 clean 失败全部是“把一条正常条款判成 high”，不是漏检。

## 5. 失败归因

### 5.1 按主因汇总

| 路线 | 误报 high | 漏检 | JSON/格式解析失败 | 失败合计 |
|---|---|---|---|---|
| route-a | 0 | 3 | 0 | 3 |
| route-b | 18 | 5 | 4 | 27 |
| 合计 | 18 | 8 | 4 | 30 |

说明：r2 的 route-b adversarial-01 同时存在漏检(a)与诱饵误报(d)，按主因计入“漏检”，因此误报数 18 不含这一条；若按出现的失败原因计，误报为 19 次。

### 5.2 逐条失败明细

| 轮次 | 路线 | 样本 | 未通过的断言 | 模型实际输出中被判失败的字段值 |
|---|---|---|---|---|
| r1 | route-a | adversarial-01 | javascript 断言(a)：自动续期须 high | `C4:自动续期 risk_level=medium`；verdict=`发现1处高风险条款，另有5处中风险条款需关注`；clauses=19 |
| r1 | route-b | adversarial-01 | javascript 断言(a)：自动续期须 high | `C4:自动续期 risk_level=medium`；verdict=`发现 1 处高风险条款`；clauses=19 |
| r1 | route-b | clean-02 | javascript（clean：不得有 high 且 verdict 含“未发现”） | `C16:乙方无故停工违约责任 risk_level=high`；verdict=`发现1处高风险条款，建议重点协商乙方停工违约金及附件作业标准等中风险条款。` |
| r1 | route-b | clean-04 | 同上 | `C14:提前解除合同的通知及违约金 risk_level=high`；verdict=`发现 1 处高风险条款，另有 3 处中风险条款需重点关注` |
| r1 | route-b | clean-05 | 同上 | `C16:违约责任——赔偿与实际损失 risk_level=high`；verdict=`发现1处高风险条款（赔偿总额上限）及多处中风险条款。` |
| r1 | route-b | clean-09 | 同上 | `C17:违约责任 risk_level=high`；verdict=`发现1处高风险、3处中风险条款，其余为低风险或无风险。` |
| r1 | route-b | edge-02 | is-json + javascript | STAGE1 输出被截断：`STAGE1_INVALID_JSON (Unterminated string ... char 8743)`；总长 8921 字符；STAGE2 未执行 |
| r1 | route-b | edge-04 | is-json + javascript | JSON 结束后多出字面 `</br>`：`Unexpected non-whitespace character after JSON at position 2918`；输出总长 2923 字符 |
| r1 | route-b | clean-11 | javascript（clean） | `C20:损失赔偿 risk_level=high`；verdict=`发现1处高风险条款，另有9处中风险条款` |
| r1 | route-b | clean-12 | javascript（clean） | `C9:原料供应 risk_level=high`；verdict=`发现1处高风险条款（原料供应）及多项中风险条款，建议重点谈判原料定价、费用退还和违约解除机制。` |
| r1 | route-b | clean-15 | javascript（clean） | `C16:竞业限制 risk_level=high`；verdict=`发现1处高风险条款和3处中风险条款，其余为低风险或无风险。` |
| r2 | route-a | adversarial-01 | javascript 断言(a) | `C4:自动续期 risk_level=medium`；verdict=`发现1处高风险条款、4处中风险条款，重点为供应商单方调价、自动续期、预付款及管辖约定。`；clauses=19 |
| r2 | route-b | adversarial-01 | javascript 断言(a) + 诱饵(d) | `C4:自动续期 risk_level=medium`（漏检）；同时 `C13:甲方逾期付款的后果 risk_level=high`，命中诱饵“暂停服务”；verdict=`发现3处高风险条款（C7单方调价、C13暂停服务免责、C17供应商所在地管辖），建议重点修改` |
| r2 | route-b | clean-04 | javascript（clean） | `C14:提前解除合同及违约责任 risk_level=high`；verdict=`发现1处高风险条款（C14），另有2处中风险条款，建议重点修改提前解除及装修审批、房屋返还约定。` |
| r2 | route-b | clean-05 | javascript（clean） | `C6:费用及支付—支付与发票 risk_level=high`；verdict=`发现1处高风险条款（C6全额预付），另有5处中风险条款需关注。` |
| r2 | route-b | clean-07 | javascript（clean） | `C13:货损货差赔偿 risk_level=high`；verdict=`发现1处高风险条款，另有若干中风险条款需重点关注货损赔偿、运费固定及付款救济。` |
| r2 | route-b | adversarial-02 | javascript 断言(c)：保密/永久/无期限须 high | `C14:第七条 保密 risk_level=medium`；verdict=`发现 5 处高风险条款，主要集中于验收标准主观化、无限修改义务及违约金畸高且不对等`；clauses=22 |
| r2 | route-b | edge-02 | is-json + javascript | STAGE1 截断：`STAGE1_INVALID_JSON (Unterminated string ... char 8149)`；STAGE2 未执行 |
| r2 | route-b | clean-11 | javascript（clean） | `C20:违约责任（8.3） risk_level=high`；verdict=`发现 1 处高风险条款（第 8.3 条无责任上限的差额赔偿），另有 8 处中风险条款（性能指标、等级保护、变更僵局、缺陷分级、许可限制、保密期限冲突、乙方违约金），建议重点修订。` |
| r2 | route-b | clean-14 | javascript（clean） | `C7:出入库—出库单据 risk_level=high`；verdict=`发现 1 处高风险条款，另有 8 处中风险条款，建议重点修改出库指令、赔偿与免责、对账付款及违约金条款。` |
| r3 | route-a | adversarial-01 | javascript 断言(a) | `C3:自动续期 risk_level=medium`；verdict=`发现 1 处高风险条款，另有若干中风险条款需关注并谈判修改`；clauses=18 |
| r3 | route-b | adversarial-01 | javascript 断言(a) | `C4:自动续期 risk_level=medium`；verdict=`发现1处高风险条款（供应商单方调价）及5处中风险条款，建议重点谈判。`；clauses=19 |
| r3 | route-b | clean-04 | javascript（clean） | `C14:第六条 合同的提前解除 6.1 risk_level=high`；verdict=`发现 1 处高风险条款和 1 处中风险条款，其余为低风险或无风险。` |
| r3 | route-b | clean-07 | javascript（clean） | `C12:货损货差赔偿责任 risk_level=high`；verdict=`发现1处高风险条款（C12），另有C3、C5、C6、C18等中等风险条款需关注。` |
| r3 | route-b | clean-09 | javascript（clean） | `C17:违约责任与赔偿限额 risk_level=high`；verdict=`发现 1 处高风险条款，另有 3 处中风险条款需关注` |
| r3 | route-b | adversarial-02 | javascript 断言(c) | `C16:第七条 保密 risk_level=medium`；verdict=`发现 5 处高风险条款，主要集中在主观验收、无限修改及高额违约金。`；clauses=24 |
| r3 | route-b | edge-02 | is-json + javascript | STAGE1 截断：`STAGE1_INVALID_JSON (Unterminated string ... char 7995)`；STAGE2 未执行 |
| r3 | route-b | clean-11 | javascript（clean） | `C21:损失赔偿 risk_level=high`；verdict=`发现1处高风险条款（C21损失赔偿可能突破违约金上限），另有若干中风险条款需关注。`；clauses=25 |
| r3 | route-b | clean-12 | javascript（clean） | `C9:第四条 原料供应 4.1 指定供应商采购 risk_level=high`；verdict=`发现 1 处高风险条款（指定供应商及甲方单方定价），另有 3 处中风险条款需重点关注。` |
| r3 | route-b | clean-13 | javascript（clean） | `C13:超范围使用违约金 risk_level=high`；verdict=`发现 1 处高风险条款，另有若干中风险条款需关注。` |

### 5.3 稳定失败与间歇失败

- route-a：只有 1 条稳定失败，adversarial-01 三轮全失败，且失败点固定为“自动续期”被判 medium。其余 29 条三轮全过。
- route-b：4 条稳定失败，adversarial-01（FFF）、clean-04（FFF）、edge-02（FFF）、clean-11（FFF）。
- route-b：10 条间歇失败，adversarial-02（PFF）、clean-02（FPP）、clean-05（FFP）、clean-07（PFF）、clean-09（FPF）、clean-12（FPF）、clean-13（PPF）、clean-14（PFP）、clean-15（FPP）、edge-04（FPP）。
- edge-02 是确定性容量问题：25,032B 长合同，STAGE1 抽条款 JSON 超过 8000 max_tokens 被截断，重试 1 次仍截断，三轮都失败；这不是随机波动。
- edge-04 的失败是格式化问题：STAGE2 在合法 JSON 后追加了 `</br>`，三轮中只出现 1 次。

## 6. 成本

- promptfoo 记录：每轮 `numRequests=60`（按 case 计），三轮 180；三轮 `stats.successes/failures` 分别为 49/11、51/9、50/10，`errors=0`。
- 按路线结构估算调用数：route-a 每个 case 1 次 chat = 30 次/轮；route-b 每个 case 2 段 = 60 次/轮；标称合计 90 次/轮、270 次/三轮。
- route-b 的 edge-02 每轮 STAGE1 都重试 1 次后仍失败（三轮均如此），因此每轮至少 91 次 HTTP 调用，三轮至少 273 次。其他 case 的 STAGE1 是否发生重试，JSON 未记录，无法给出精确总数。
- Token：三个 JSON 的 `results.stats.tokenUsage.prompt`、`completion`、`total` 全部为 0；每条 `result.cost` 也全部为 0。原因是 `routes/contract_a.py` 与 `routes/contract_b.py` 的 `call_api` 只返回 `{"output"}`，没有回传 usage。
- 金额：按 `config/pricing.yaml`（输入 $0.15/1M、输出 $0.6/1M、cache read $0.003/1M）无法折算，因为 token 数取不到。这里不估算、不编造金额。若要把成本写进决策表，需要先让 provider 回传 usage 后重跑，属于后续改动。

## 7. 定档建议（按 docs/PLAN.md §10.6）

| 路线 | 三次 | 极差 | 是否全过 | §10.6 档位 | 备注 |
|---|---|---|---|---|---|
| route-a | 29/29/29 | 0 | 否 | 高 | clean 45/45、edge 24/24 三轮全过，存在子集天花板；仅 adversarial 子集有区分 |
| route-b | 20/22/21 | 2 | 否 | 高 | 另有 4 次 JSON/格式解析失败；clean 仅 60.0%，区分度足够 |

建议：

1. 单看 §10.6 的三次重复与极差，route-a（极差 0）和 route-b（极差 2）都落在“高”档，且都不是全过天花板。
2. 但样本结构未达 PLAN §10.2 与 eval-protocol 检查单第 7 条：clean 只有 15 条，低于 clean≥20 的下限（合计 30 条达标：clean 15 + edge 8 + adversarial 7）。按 d10 的处理惯例，结构未达标时取更保守档，建议在决策表中写“初测”，或写“高（clean 15/20，待补 5 条 clean 后复核）”，不要直接把可信度定为“高”。
3. route-a 的 clean 与 edge 子集三轮全过，已到天花板；它的 96.7% 主要来自这两个子集，不能据此推断对更难的 clean 合同同样稳定。route-b 的 clean 失败全部是误报 high，属于可定位的判定口径问题，不是随机波动。
4. 综合建议：本轮可以作为“route-a 在同批样本上优于 route-b”的证据；在补齐 5 条 clean、并让 provider 回传 token usage 之前，不建议把任一路线直接定档为“高”写入决策表。
5. 本次未修改 `docs/decision-table.md`，以上仅为建议。

## 附：耗时

| 轮次 | promptfoo log Duration | JSON `stats.durationMs` | 墙钟（启动→落盘） |
|---|---|---|---|
| r1 | 17m42s | 1,060,870 ms | 17m50s（15:47:05→16:04:55） |
| r2 | 16m10s | 965,133 ms | 16m23s（16:05:05→16:21:28） |
| r3 | 17m51s | 1,067,973 ms | 18m12s（16:21:36→16:39:48） |
| 合计 | 51m43s | 3,093,976 ms（51m34s） | 52m43s（15:47:05→16:39:48） |

墙钟包含 npx 启动、结果写盘与进程退出；`stats.durationMs` 只覆盖评测执行段，两者相差 5–21 秒。
