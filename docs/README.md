# decide-kit

## 这是什么

一个办公场景的路线选型台：8 个场景，每个场景放 2 条都能实际部署的路线同台跑，同一批样本、同一套字段级断言，每条路线重复 3 轮，最后产出一张带可信度分级的决策表。判据不是「哪个回答看起来更好」，而是「哪条路线在固定样本上稳定过更多条」。

规模（2026-11-29 统一口径）：8 套测试配置，每场景 50 条样本，2 条路线 × 3 轮，主表共 **2,400 个 case-run**（8 × 50 × 2 × 3）。仓库现有样本文件 446 个（含 train 与语料；kb/gold 标注另计），`tests/` 下 2,259 条 javascript 断言，`routes/` 19 个 route 文件，`report/` 168 个文件，`docs/` 共 1,340 行。

## 为什么做这个

市面上讲「AI 能干什么」的内容多，讲「这个场景该用哪条路线、凭什么」的少。本项目的做法是：每个场景先写样本和 GT，再把两条路线的差异收敛到同一套断言上，跑完从结果文件复算，不采信跑批过程的自我描述。结论后面有样本、有断言、有重复次数，也有明确标注的失败与限制。

八个场景的推荐路线、通过率与可信度见 `docs/decision-table.md`；逐场景失败归因见 `docs/failures.md`；跑批检查单见 `docs/eval-protocol.md`。

## 目录结构

以下路径均来自仓库实际文件：

```text
decide-kit/
├─ config/
│  └─ pricing.yaml                 # 唯一的成本口径（网关标价，等效 USD）
├─ docs/
│  ├─ PLAN.md                      # 计划与评测协议（10.1-10.8）
│  ├─ PROGRESS.md                  # 逐日进度与成本记录
│  ├─ decision-table.md            # 八场景决策表
│  ├─ eval-protocol.md             # 跑批前检查单（10 条）
│  └─ failures.md                  # 分场景失败归因
├─ prompts/                        # 每场景 a/b 两条路线的提示词
│  ├─ contract_a.txt / contract_b.txt
│  ├─ meeting_a.txt
│  ├─ sheet_a.txt / sheet_b.txt
│  ├─ kb_a.txt / kb_b.txt
│  ├─ ticket_a.txt / ticket_b.txt
│  ├─ invoice_a.txt / invoice_b.txt
│  ├─ weekly_a.txt / weekly_b.txt
│  └─ resume_a.txt / resume_b.txt
├─ routes/                         # 自写 provider（Python），共 19 个 route 文件
│  ├─ contract_a.py / contract_b.py / contract_a2.py / contract_b2.py
│  ├─ meeting_a.py
│  ├─ sheet_a.py / sheet_b.py
│  ├─ kb_a.py / kb_b.py / kb_gold.py
│  ├─ ticket_a.py / ticket_b.py
│  ├─ invoice_a.py / invoice_b.py
│  ├─ weekly_a.py / weekly_b.py
│  └─ resume_a.py / resume_b.py
├─ samples/                        # 自造样本与 GT，共 446 个文件（含 train 与语料；gold 另计）
│  ├─ contract/                    # 50 条 .md
│  ├─ meeting/                     # 50 条 .md
│  ├─ sheet/                       # 50 条 .md
│  ├─ kb/{corpus,gold,q}/          # 语料、20 份 GT json、50 条问题
│  ├─ ticket/{train,test}/         # 40 条 train + 50 条 test
│  ├─ invoice/test/                # 50 条 OCR 文本化样本
│  ├─ weekly/test/                 # 50 条多源材料
│  └─ resume/{jd.md,test}/         # 1 份 JD + 50 条虚构简历
├─ tests/                          # 8 套字段级断言，共 2,259 条
│  └─ contract.yaml / meeting.yaml / sheet.yaml / kb.yaml /
│     ticket.yaml / invoice.yaml / weekly.yaml / resume.yaml
├─ tools/                          # 断言生成、GT 校验、离线重判
│  ├─ gen_*_tests.py
│  ├─ check_sheet_gt.py
│  ├─ regrade_weekly.py
│  └─ summarize_kb_baseline.py
├─ report/                         # 跑批原始结果与汇总，共 168 个文件
│  ├─ d38-contract-r{1,2,3}.json / d39-meeting-r{1,2,3}.json
│  ├─ d40-sheet-r{1,2,3}.json / d41-kb-r{1,2,3}.json
│  ├─ d42-ticket-r{1,2,3}.json / d43-invoice-r{1,2,3}.json
│  ├─ d44-weekly-r{1,2,3}.json / d45-resume-r{1,2,3}.json
│  └─ d*-baseline.md / d*-baseline.html / d25-logs/
└─ promptfooconfig*.yaml           # 每个场景一份评测配置，共 8 套
```

## 八个场景

| 场景 | 路线A | 路线B | 差值 | 档位(A/B) | 新样本偏差 |
| --- | ---: | ---: | ---: | --- | --- |
| 合同条款审查 | 94.7% | 72.7% | +22.0 | 中 / 低 | 混合，偏差小 |
| 会议纪要提待办 | 96.7% | 56.7% | +40.0 | 高 / 中 | B 偏乐观 |
| 表格数据清洗 | 96.0% | 82.7% | +13.3 | 高 / 高 | 混合（新样本对 B 更难） |
| 内部知识库问答 | 86.7% | 80.7% | +6.0 | 中 / 中 | 偏保守 |
| 客服工单分类 | 100% | 62.0% | +38.0 | 低（天花板）/ 高（低质） | kNN 偏乐观 |
| 发票信息提取 | 86.7% | 87.3% | −0.6 | 高 / 中 | 偏乐观 |
| 周报生成 | 56.7% | 74.7% | −18.0 | 中 / 中 | 明显偏保守 |
| 简历初筛 | 92.0% | 76.7% | +15.3 | 高 / 高 | 略偏保守 |

差值为 A − B（百分点）。两条路线各自的具体形态、档位依据与逐场景偏差幅度见 `docs/decision-table.md`。

## 三条跨场景结论

**A. 抽取类任务两条路线差距 ≤13 点，且不稳定。** 表格 13.3、知识库 6.0、发票 −0.6（已打平）。**差值 5 点以内不选型，看成本与延迟。**

**B. 两段式/分步式路线几乎全线更差。** 合同 −22.0、会议 −40.0、简历 −15.3、表格 −13.3；唯一例外是周报 **+18.0**，原因是第二段承担了篇幅控制，不是「先抽再写」本身有效。

**C. 满分路线只能按成本选。** 工单 few-shot 150/150，质量维度已无信息量；同场景 kNN 62.0%，但中位延迟 0.04 秒 vs 9.54 秒、成本为 0，只能作零成本兜底或影子流量。

## 口径说明

本仓库所有数字在 2026-11-28 统一为顶层 `reasoning_effort:"none"`（思考关闭）。此前部分数字是在嵌套 `reasoning:{effort:none}` 下采集的，而该写法在网关上**无效**（实测 reasoning_tokens 271 vs 0），两类数字不可混用。

## 怎么复现

需要本机 Magpie 网关（`http://127.0.0.1:3425/v1`）在线，且不要 export `HTTP_PROXY` / `HTTPS_PROXY`。跑批前按 `docs/eval-protocol.md` 逐项检查。

```bash
# 1. Node 26 放到 PATH 最前
export PATH="/c/Users/User/AppData/Local/hermes/tools/node-26.12.1-win32-x64:$PATH"
node -v                      # v26.12.1
npx promptfoo --version      # 0.126.0

# 2. 网关探活，必须返回 200
curl -s -o /dev/null -w '%{http_code}\n' \
  http://127.0.0.1:3425/v1/models \
  -H "Authorization: Bearer magpie"

# 3. 跑一个场景（以发票为例），结果写到 report/
npx promptfoo@0.126.0 eval -c promptfooconfig-invoice.yaml \
  --no-cache --repeat 3 -o report/invoice-rerun.json
```

其余场景将 `-c` 换成对应配置：`promptfooconfig.yaml`（合同）、`promptfooconfig-calib.yaml`（合同 2×2 校准）、`promptfooconfig-meeting.yaml`、`promptfooconfig-sheet.yaml`、`promptfooconfig-kb.yaml`、`promptfooconfig-ticket.yaml`、`promptfooconfig-weekly.yaml`、`promptfooconfig-resume.yaml`。

## 已知限制与缺陷

1. **样本每个场景 50 条，仍不算大。** 单条样本在 edge/adv 子集里权重仍高，结论只适合描述这批固定样本。
2. **新样本难度不齐。** 会议 B 偏乐观 25.0 点、周报 A 偏保守 33.3 点，方向相反；逐场景标注见上表与 `docs/failures.md` §13.3。
3. **知识库判分口径冻结于 D20。** 同一批模型输出，判分口径改三轮，分数 26.33 → 27.33 → 28.33；跨口径数字不可直接比较。
4. **发票冲突判定口径未统一。** r3 两路线各 5 次「应标记冲突但 conflict=false」，占该场景全部失败的七成，需先定口径再重跑。
5. **周报 conflict 定义需写进提示词。** r1 fill 有 18 次把「计划 vs 完成」「上周 vs 本周」误判为材料矛盾，判据定义（conflict = 事实互相矛盾）目前只在文档里。
6. **合同 max_tokens 需提高。** 344 次调用中 1 次 `finish_reason=length`、`completion_tokens=8000` 顶格，输出 15,217 字符；上限需从 8000 提到 16000。

## 成本

规模按主表口径：8 场景 × 50 样本 × 2 路线 × 3 轮 = **2,400 个 case-run**，其中 kNN 路线不产生模型调用。

下表金额来自各场景 report 已记录的调用数与 token 折算，**尚未按 50 条样本重算**（调用数均为 30 条样本时代的记录），因此只是「已折算部分」，不是八场景全量总成本。与 `docs/项目总览.md` 的说明一致：全量成本未实测。

| 场景 | 调用数 | 折算金额 | 来源 |
| --- | ---: | ---: | --- |
| 内部知识库问答 | 360 | $0.255（$0.085/轮 × 3） | docs/PROGRESS.md D6f |
| 发票信息提取 | 120 | $0.0380 | report/d8-baseline.md §5 |
| 周报生成 | 360 | $0.034（下界，报告注明实际约 1.5–2 倍） | report/d9-baseline.md §6 |
| 简历初筛 | 189 | $0.057 | report/d10-baseline.md §7 |
| 客服工单分类 | 60 | $0.0119 | report/d7-baseline.md §5 |

合同、会议、表格三个场景的 provider 未回传 tokenUsage，本轮未折算。所有金额按 `config/pricing.yaml` 的口径（in $0.15 / out $0.6 每 1M token，本机 Magpie 网关标价）计算，是**等效 USD 折算**；实际扣的是账号积分，不能当现金账单报。

## 演示

面向面试的演示页：`demo/index.html`（单文件，内联 CSS/JS，无外部资源）与 `demo/server.py`（FastAPI，复用 `routes/*.py` 的 `chat()`）。

- 双击 `启动演示.bat`：检查 3425 网关 → 在 8317 端口起 uvicorn（可用 `DECIDEKIT_PORT` 覆盖）→ 打开浏览器。
- 直接双击 `demo/index.html` 也能看：页面会静默切到回放模式，使用 `demo/seed/*.json` 中预录的 report 原始输出。
- 页面只放三个已验证场景：工单分类（100%，150/150）、简历初筛（decision 299/300）、发票字段抽取（断言级 98.7%，invoice-raw 三轮均值）。每条回放数据的 `source` 字段标注 report 文件与轮次。
- 实时与回放的区分：卡片右下角 mode 标识（绿点「实时」/ 黄点「回放（已预录实测输出）」）；回放时卡片顶部有黄条，不把预录结果说成本次调用。
- 页面启动时请求同源 `/api/health`（1200ms 超时），失败则静默回放；`server.py` 的 CORS 仅用于本地演示。

| 方法 | 路径 | 请求体 |
| --- | --- | --- |
| POST | `/api/ticket` | `{"text": "工单原文"}` |
| POST | `/api/resume` | `{"text": "简历原文", "jd": "可选"}` |
| POST | `/api/invoice` | `{"text": "OCR 文本"}` |
| GET | `/api/health` | — |

手动启动服务：`python -m uvicorn demo.server:app --host 127.0.0.1 --port 8000`。

### 批量导入（需要先起本地服务）

双击 `启动演示.bat`（会先探 3425 网关再起 8000 服务）后，三个岗位台顶部各有「批量导入」区：把文件拖进去或点「选择文件」，逐个交本地服务处理，结果显示为「自动放行 / 需人工 / 失败」，并直接并入该台列表，汇总标签与页脚同步重算。

- 支持 `.txt` `.md` `.markdown` `.csv` `.tsv` `.json` `.log` `.docx` `.xlsx` `.pdf`
- `.docx` / `.xlsx` 由 `demo/ingest.py` 用标准库解析（不依赖 python-docx / openpyxl）；`.pdf` 用 `pypdf` 抽文本层
- **扫描件 PDF 不支持**（无文本层），需先 OCR 或改用电子发票；`.doc` / `.xls` / 图片会被拒绝并说明原因（本机没接 OCR）
- 单文件上限 5 MB，单批最多 30 个，超过 6 万字的正文会截断；服务端超限直接返回 413，不进入解析
- 直接双击 `demo/index.html`（回放模式）时导入区置灰——没有后端就无法调模型
- 导入结果只存在当前页面，刷新即丢

### 如果真要上生产，还差什么

按「会真的出问题」排序，不是按技术栈清单：

1. **导入结果只落 JSON 单文件**（`demo/data/import-history.json`，每岗位上限 200 条）。数据量一大就会被滚掉，多进程写会互相覆盖。真要上生产，第一步是换 SQLite/Postgres，并按批次建表。已加 90 天留存期清理（`DECIDEKIT_RETENTION_DAYS` 可调）与删除审计。
2. **登录与审计**：已加可选令牌与最小 RBAC（`DECIDEKIT_AUTH=on` 时生效，`/api/health` 会回显 `auth` 状态），审计覆盖导入、改判、删除、清理。
3. **限流与配额**：已用 sqlite 跨进程共享配额，四个会调模型的入口共用 30 次/分钟（服务端无批量端点，由前端队列逐个提交）。
4. **模型调用没有超时预算与失败熔断**。单次 2–4 秒，一批 200 个约 10 分钟；连续失败时不会自动停，只会逐条报错。

其余边界：图片与扫描件 PDF 不处理（本机无 OCR，电子发票 PDF 可抽文本层）、`.xlsx` 只读第一个工作表、导入历史刷新不丢但换浏览器不共享。
