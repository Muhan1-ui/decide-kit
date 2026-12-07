# PROGRESS
- 2026-11-27 写出 docs/PLAN.md（阶段 1 完成）
- 2026-11-27 D1 完成：promptfoo 0.126.0（npx 缓存），provider openai:chat:deepseek-flash，2/2 case 全过，报告 report/d1-smoke.html（44,622 B）
- 单价已核实写入 config/pricing.yaml：输入 0.3 / 输出 1.2 USD 每 1M token（peak 时段 + cache miss 口径）；下一步 D2 = 合同场景 20 条样本 + tests/contract.yaml（需先确认代理 7892 已监听）
- 2026-11-27 D1b：provider 换成本机 Magpie 网关 workbuddy/deepseek-v4.1-flash（http://127.0.0.1:3425/v1），2/2 仍全过，报告 report/d1b-gateway.html；pricing.yaml 改为网关标价 in 0.15 / out 0.6（等效折算，实扣积分）
- 2026-11-27 D2a：合同场景 3 条样板（clean/edge/adversarial）+ tests/contract.yaml，待人工验质量后再铺到 20 条
- 2026-11-27 D2b：结构化 JSON + 字段级断言已写入；首跑 6/6 ERROR（网关 3425 掉线，报告 report/d2-contract-v2.html 的前一版 d2-contract.html 留作证据）；重跑结果 A 路线 0/3、B 路线 0/3，另一份报告 report/d2-contract-v2.html（重跑无 ECONNREFUSED：clean-01 两路 FAIL，输出以 "Thinking:" 开头非合法 JSON；adversarial-01、edge-01 四条 ERROR，网关 502 empty reply，2000 max_tokens 全部耗在 reasoning）
- 2026-11-27 D2c：定位两大病因（模型把思考写进 content 导致非 JSON；max_tokens 2000 被思考吃光报 502 空回复）；已改 provider（max_tokens 8000 + passthrough.reasoning.effort=none）；重跑 A 路线 0/3、B 路线 0/3，报告 report/d2-contract-v3.html（502 已消失；但 6 条输出仍以 "Thinking:" 开头，eval 统计 reasoning 15,420 token，passthrough 写法在 promptfoo 下未生效，手写请求同参数则输出干净 JSON，待查 promptfoo 实际请求体）
- 2026-11-27 D2d：改用自写 provider（routes/contract_a.py 单段 / contract_b.py 真两段式），请求体显式带 reasoning.effort=none + max_tokens 8000；结果 A 路线 2/3、B 路线 1/3，报告 report/d2-contract-v4.html（另存 report/d2-contract-v4.json 供逐 case 取数；6 条输出均为合法 JSON、无 "Thinking:"；A 败在 adversarial-01 漏检自动续期；B 败在 clean-01 误报 2 处 high、adversarial-01 漏检自动续期 + 诱饵“暂停服务”误判 high）
- 2026-11-27 D3a：样本铺到 20 条（10 clean / 5 edge / 5 adversarial），tests/contract.yaml 扩到 20 条 test，尚未跑批（baseline 下一轮）
2026-11-27 D3b baseline：clean-01 占位名全部替换为真实地名；40 case 跑完，route-a 通过 19/20、route-b 通过 12/20，报告 report/d3-baseline.html
2026-11-27 D3c 2×2 消融：A 无校准 19/20、B 无校准 12/20、A2 有校准 19/20、B2 有校准 17/20；报告 report/d3-calib.html
2026-11-27 D3d 固化：docs/failures.md（96 行，四组对比+13 条失败+5 条结论，各带证据）、docs/decision-table.md（合同首行，可信度中等）；待查：B2 短文档 position 1258 截断
2026-11-27 D4a1：会议纪要 clean-01~10 共 10 条落盘（待办数 3,4,3,3,3,3,3,3,4,4 合计 33；GT 与正文核对结果见回报）
2026-11-27 D4a2：会议纪要 edge-01~05 落盘（edge-01 为 19,595 字节超长会议）；clean-01/02/09 三处歧义措辞收紧（GT 仍为 3/4/4）
2026-11-27 D4a3：会议纪要 adversarial-01~05 落盘，20 条样本齐；tests/meeting.yaml 待下一批
2026-11-27 D4b：会议纪要评测链路就位（tools/gen_meeting_tests.py 由 GT 注释生成 tests/meeting.yaml 20 条断言、prompts/meeting_a.txt、routes/meeting_a.py、promptfooconfig-meeting.yaml），未跑批
2026-11-27 D4c：会议纪要 A 路线 baseline，20 case 跑完，通过 20/20（clean 10/10、edge 5/5、adv 5/5），报告 report/d4-baseline.html
2026-11-27 D5b：表格清洗 20 条样本齐；GT 升级为六字段（表格行/删除重复/删除汇总/清洗后行数/修正/类型），恒等式 表格行−删除重复−删除汇总=清洗后行数 由 tools/check_sheet_gt.py 全校验通过

2026-11-27 D5d：表格清洗 A/B baseline（--repeat 2，80 case）；正确率 route-a 34/40、route-b 32/40；两次一致 route-a 6/20、route-b 15/20；报告 report/d5-baseline.html
2026-11-27 D5e：修 4 条 GT 缺陷后重跑（--repeat 2）；route-a 39/40、route-b 38/40；可复现 13/20 vs 18/20；报告 report/d5b-fixed.html
2026-11-27 D5f 收口：failures.md 增表格清洗章（GT 缺陷审计 5 条 + 结论 4 条 + 待查 2 条）、decision-table 增第三行（可信度中等偏低）
2026-11-28 D6a：PLAN 增补第 10 节评测协议（10.1-10.8）、新建 docs/eval-protocol.md 跑批检查单；未跑 eval
2026-11-28 D6b：修 10.6 可信度分级逻辑冲突，三档改为互斥
2026-11-28 D6d：场景4 20 条问题落盘（clean 10 / edge 5 / adv 5，含 1 条应拒答），引用章节号已逐条比对语料核实
2026-11-28 D6f：场景4 baseline（repeat 3，120 case）；kb-full 13/60、kb-rag 13/60；失败分布 拒答 20·要点 78·禁含 23·引用 1·数字溯源 11·非JSON 0；耗时 231 秒；120 次调用；估算成本约 $0.085（tokenUsage 未回传，按字符折算）；报告 report/d6-baseline.html（json 同目录）
2026-11-28 D6g：金标准自检——20 份手写答案跑同一套断言，通过 19/20；唯一失败 edge-03（要点「13天」与数字溯源互斥：语料全文无「13」，quote 无法提供该数字）；断言过严类型归纳见回报
2026-11-28 D6i-1：三处断言残留修正（要点补同义说法、数字溯源排除章节号、禁含对引用原文豁免）；金标准 20/20
2026-11-28 D6i-2：baseline 第三次（repeat 3，120 case）；kb-full 45/60、kb-rag 42/60；报告 report/d6c-baseline.html
2026-11-28 D6p：数字溯源豁免问题数字，离线重判 v3.1（7 条翻转，全 adv-04），full 55.00·rag 52.33
2026-11-28 D6q：决策表第四行 + failures.md 第 7 节（知识库章）+ PROGRESS 落账
2026-11-28 D7a：场景5 工单分类 40 条 train + 20 条 test（含 5 条对抗）落盘，断言与 provider 待下一批
- 2026-11-28 D7b：场景5 链路就位（gen_ticket_tests.py 20 条 test/61 条断言、ticket_a few-shot / ticket_b BM25-kNN 双路线）；kNN 离线准确率 16/20，未跑 LLM baseline
2026-11-28 D7c-1：工单分类口径明确为「核心诉求动作」，adv-02 GT 补次要诉求=商品质量，重生成 20 条断言
2026-11-28 D7c-2：场景5 A/B baseline（repeat 3，120 case/轮）；ticket-llm 60/60、ticket-knn 42/60；报告 report/d7-baseline.md
2026-11-28 D7d：决策表第五行 + failures.md 第 8 节（工单分类章）：llm 20/20×3、knn 14/20×3，成本 $0.0119 vs $0
2026-11-28 D8a：场景6 发票提取 20 条文本化样本落盘；因无真实发票图与 OCR 引擎，改为「OCR 文本 + 噪声」适配（偏离 PLAN 的多模态方案，已记录）
2026-11-28 D8b：场景6 链路就位（20 条断言含金额容差/名称归一化/冲突标记、invoice-raw 直抽 / invoice-clean 正则清洗后抽），未跑批
2026-11-28 D8c：场景6 A/B baseline（repeat 3，120 case/轮）；invoice-raw 56/60、invoice-clean 55/60；字段级准确率与冲突标记见 report/d8-baseline.md
2026-11-28 D8d：决策表第六行 + failures.md 第 9 节（发票提取章）：raw 56/60、clean 55/60，7/8 字段 100%

2026-11-28 D9a：场景7 周报生成 20 条多源样本落盘（含 5 条对抗：编造/计划当完成/张冠李戴/已取消/数字无出处）
2026-11-28 D9b：场景7 链路就位（GT 补归属字段、7 类断言含分区归属与字数容差、weekly-fill 单段 / weekly-digest 两段），未跑批
2026-11-28 D9d-1：场景7 GT 关键词短词化 + 比对归一化（新增可选 数字 字段）+ 冲突要求逐条核对（20 条仅 edge-01 真矛盾）+ 字数区间按材料规模改为 100-340；weekly_b 第二段改为「直接写条目不复述规则」
2026-11-28 D9d-2：场景7 v2 baseline 未完成——r1 weekly-fill 12/20、weekly-digest 17/20，fill 未达 14 门槛，按约定停跑，未跑 r2/r3、未出 report/d9-baseline.md
2026-11-28 D9e：场景7 v2 baseline 三次（repeat 3）；weekly-fill 41/60、weekly-digest 51/60；报告 report/d9-baseline.md
2026-11-28 D9f-1：场景7 三次跑批统一离线重判（当前 GT），翻转 1 条全部集中在 clean-03（r1 digest 必提），其余 845/846 条断言 diff 为空
2026-11-28 D9f-2：决策表第七行 + failures.md 第 10 节；重判后 digest 18/17/17（均 17.33、极差 1）、fill 12/14/15（均 13.67、极差 3）
2026-11-28 D10a：场景8 简历初筛 1 份 JD + 20 条虚构简历落盘（含大厂诱饵/夸大/关键词堆砌/时间造假 4 类对抗）
2026-11-28 D10b：场景8 链路就位（21 条 / 7 类断言含分数-结论自洽与否定项空数组、resume-direct 直打 / resume-rubric 打分卡），未跑批
2026-11-28 D10c：场景8 A/B baseline（repeat 3，126 case/轮）；resume-direct 60/63、resume-rubric 57/63；决策混淆矩阵见 report/d10-baseline.md
2026-11-28 D10d：决策表第八行 + failures.md 第 11 节（简历初筛章）；direct 60/63、rubric 57/63，decision 126/126 全对——八个场景全部收口
2026-11-28 D11：docs/README.md + docs/一页纸.md 落盘（八场景收口文档）
2026-11-28 D12c：会议纪要与表格清洗样本各扩至 30 条（meeting 新增 clean-11~15/edge-06~08/adversarial-06~07，老 20 条深比较 20/20 一致；sheet 新增 10 条覆盖金额/日期混排、两行表头、中间合计行、合并单元格与真空行、汇总词误导，check_sheet_gt 30/30、老 20 条 20/20 一致）；报告 report/d12c-meeting-sheet.md；未跑评测
2026-11-28 D12f：KB 问答样本扩至 30 条（clean 11~15 / edge 06~08 / adversarial 06~07，老 20 条深比较 20/20 一致；覆盖跨文档组合、一步算数、不适用拒答、同术语两篇口径、数字陷阱）；tests/kb.yaml 30 条 / 206 断言；报告 report/d12f-kb-samples.md；gold 校准集未扩；未跑评测
2026-11-28 D12d-ticket：工单分类 test 扩至 30 条（clean 15 / edge 8 / adv 7；新增主次诉求、纯情绪、成因/诉求错位、超短、发错货跨类别边界、专票、售前规则、质量咨询、产品建议）；tests/ticket.yaml 30 条 / 94 断言；train 未动，老 20 条深比较 20/20 一致；报告 report/d12d-samples.md；未跑评测
2026-11-28 D12d-invoice：发票提取 test 扩至 30 条（clean 15 / edge 8 / adv 7；新增个人抬头括号变体、混合税率、小数数量、正常备注/他票号、免税、税率空反推、发票号换行、明细 #### 遮挡、双购买方、明细和≠合计）；tests/invoice.yaml 30 条 / 330 断言；新增 10 条逐行验算通过，老 20 条深比较 20/20 一致；报告 report/d12d-samples.md；未跑评测
2026-11-28 D12g：weekly / resume 样本各扩至 30 条（weekly 新增 clean-11~15 / edge-06~08 / adv-06~07，resume 新增 clean-11~15 / edge-06~07 / adv-06~07）；tests/weekly.yaml 212 断言、tests/resume.yaml 194 断言，老 20/21 条断言数不变（121/115 条 javascript），node+js-yaml 校验 PASS；报告 report/d12g-weekly-resume-samples.md；未跑评测
2026-11-28 D33：contract / meeting 样本各扩至 50 条（clean 25 / edge 13 / adv 12；contract 新增 clean-16~25、edge-09~13、adversarial-08~12，手写 case 补到 50 条；meeting 同名 20 条按 D29 判据写 GT 后重生成 tests/meeting.yaml 50 条）；老 30 条 node+js-yaml 深比较 contract 30/30、meeting 30/30 一致；报告 report/d33-contract-meeting-samples.md；未跑评测
2026-11-28 D34：sheet / kb 样本各扩至 50 条（clean 25 / edge 13 / adv 12；新增 clean-16~25、edge-09~13、adversarial-08~12）；gen_sheet_tests 50 条、check_sheet_gt 50/50、gen_kb_tests 50 条 / 342 断言；老 30 条 node+js-yaml 深比较 sheet 30/30、kb 30/30 一致；报告 report/d34-sheet-kb-samples.md；未跑评测
2026-11-28 D35：ticket / invoice 样本各扩至 50 条（clean 25 / edge 13 / adv 12；新增 clean-16~25、edge-09~13、adversarial-08~12）；tests/ticket.yaml 50 条 / 156 断言、tests/invoice.yaml 50 条 / 550 断言；invoice 50 条金额自洽 50 条 / 不自洽 0 条；老 30 条 node+js-yaml 深比较 ticket 30/30、invoice 30/30 一致；报告 report/d35-ticket-invoice-samples.md；未跑评测
2026-11-28 D36：weekly / resume 样本各扩至 50 条（clean 25 / edge 13 / adv 12；新增 clean-16~25、edge-09~13、adversarial-08~12）；tests/weekly.yaml 50 条 / 353 断言、tests/resume.yaml 50 条 / 327 断言（必中 27 条）；老 30 条 node+js-yaml 深比较 weekly 30/30、resume 30/30 一致；weekly 生成器新增可选「冲突=」字段并保留旧集合回退；报告 report/d36-weekly-resume-samples.md；未跑评测
2026-11-29 D49：演示页重做——demo/index.html 单文件（三场景 × 6 条回放，数据取自 report 并带 source）、demo/server.py（FastAPI 复用 routes/*.py 的 chat()，/api/ticket|resume|invoice + /api/health）、demo/seed/*.json 溯源、启动演示.bat + demo/start.ps1；docs/README.md 增「演示」节；未跑批量评测
2026-11-29 D50：演示页从「单评测台」扩成四个入口——`demo/index.html` 单文件内联四个视图（`view-eval` / `view-invoice` / `view-resume` / `view-ticket`），导航「评测台 / 财务·发票 / HR·简历 / 客服·工单」；新增 `tools/build_demo_data.py` 从 `report/d43-invoice-r1.json`、`report/d45-resume-r1.json`、`report/d42-ticket-r1.json` 各抽 50 条真实跑批结果生成 `demo/data/bundle.json`（发票 43绿/7黄/0红、简历 45/5/0 + 漏斗 24面试/5待定/21不通过、工单 46自动/4待人工），数据以 `<script id="data" type="application/json">` 内联进 HTML 以适配 file:// 打开；三堆分拣规则=断言通过→绿、人审类断言未过或工单置信度≤阈值→黄、JSON不可解析→红；构建任务 error_max_turns（76轮/$5.20）但四个视图与交互均已人工点击验证
2026-11-29 D51：工单台人审阈值文案由 0.8 统一为 0.9（数据本就按 0.9 切堆），并在页脚注明依据——实测 50 条中最低置信度 0.82，用 0.8 将无一条进入人工队列；同步改评测/说明处的规则复述；未跑评测
2026-11-29 D55：演示页视觉层改为深色后台并重写 CSS 与骨架——左侧 232px 固定边栏（四个入口：评测台/财务·发票/人事·简历/客服·工单）、页面头 + 右侧三按钮、汇总标签行、发丝线 rgba(255,255,255,.08)、画布 #0A0A0B、卡面 #121214、全文件只保留 1 处 box-shadow（抽屉层）；四个视图 id 与全部交互（行点开抽屉、卡片改判、筛选、搜索、随机抽查、导入）经浏览器逐个点过；改动前版本备份于 %TEMP%\index-before-d54.html
2026-11-29 D56：评测台补一条汇总标签行（全部 8 / 高 4 / 中 3 / 低 1，按 A 路线定档筛选，计数由 EVAL_ROWS 渲染时现算，不写死）；实测点四个标签分别得 8/4/3/1 行，横向溢出 0px
2026-11-29 D57：新增「批量导入 → 直接交模型处理」——新建 `demo/ingest.py`（标准库 zipfile 解析 docx/xlsx，文本类按 utf-8-sig→gb18030 解码，超 6 万字截断），`demo/server.py` 增 `POST /api/run/{role}`（role ∈ invoice|resume|ticket，multipart 单文件，返回 ok/stage/name/kind/chars/pile/latency_ms/output/raw；`/api/health` 增 `batch` 与 `supported`），`demo/index.html` 三个岗位台各加拖放导入区（串行上传、逐行状态、结果并入列表并重算汇总）；实测发票 50→53 行（自动放行 43→44 / 需人工 7→9），工单 51→52，简历 50→52（进面 24→25 / 淘汰 21→22），单文件 1.9–4.3 s，PDF 在 13 ms 内被拒并提示转文本，fixture.docx 抽取 61 字并被正确读出 invoice_no/销售额/合计；顺带修正 `_pile()` 两处字段名错误（`INVOICE_REQUIRED` 误写 date/tax_amount/total_amount、resume 用「进面/不进面」却按「是」判断），修正后 clean-01 判 auto、adversarial-01 判 review
2026-11-29 D58：导入队列网络失败文案改为「连不上本地服务，请确认「启动演示.bat」的窗口还开着」，0 字节文件直接标「文件为空」；实测杀掉服务后导入显示该文案并用时 2.0 s，后续文件不中断
2026-11-29 D62：三个岗位台的 CSV 导出统一加「来源文件」列——发票 `#invExport` 早已有该列（表头 9 列：发票号/销售方/购买方/不含税/税额/合计/状态/冲突/来源文件），本轮补齐简历 `#rsExport`（7 列）与工单 `#tkExport`（7 列：工单编号/模型类别/当前类别/置信度/状态/原文/来源文件）；导入行显示原始文件名（如 clean-01.md / adversarial-01.md），原有数据行显示样本 id（如 edge-11），工单导入行的「工单编号」显示文件名、「来源文件」写「导入」；实测三台导出可打开、行数与页面一致
2026-11-29 D63：`POST /api/run/{role}` 成功返回增加 `text` 字段（抽取正文截断到 6000 字），前端导入样本把 `input: r.text` 存下，修掉「导入记录在抽屉和 CSV 里原文为空」的缺口；实测导入 adversarial-01.md 后抽屉原文完整
2026-11-29 D64：`ingest.extract()` 增加清洗——去掉样本文件里的 `<!-- GT: … -->` 注释并压缩连续空行；同一份工单文件抽取正文由 800 字降到 162 字纯正文（`'<!--' in text` 为 False）；工单抽屉「工单编号」对导入行改为显示文件名
2026-11-29 D65：工单抽屉顶部标题也改为显示文件名（`工单 adversarial-02.md`），与「工单编号」一致；实测导入 adversarial-02.md 后标题/编号/原文三处均正确，抽屉内无 `<!--` 残留
2026-11-29 D67：批量导入加本地持久化历史——`demo/server.py` 新增 `demo/data/import-history.json`（按岗位分组、每岗位上限 200 条、先写 .tmp 再 os.replace 原子替换、损坏时备份为 .bak 后重建），`POST /api/run/{role}` 成功时追加记录并回传 `id`，新增 `GET /api/history/{role}`（role 支持 invoice|resume|ticket|all）与 `DELETE /api/history/{role}`；`demo/index.html` 在能连后端时用 `loadHistory()` 把历史回灌进 `DATA[role].samples`（按 id 去重），导入区汇总行显示「本地历史 N 条」并新增「清空历史」按钮（confirm 确认后删磁盘记录并移除页内导入行）；实测：导入 clean-06.md 后 50→51 行且汇总显示「本地历史 1 条」，整页刷新仍为 51 行（1 条导入行），点清空历史回到 50 行、磁盘该岗位清空、工单岗位历史不受影响；抽取失败（PDF、空文件）不入库；只支持整体清空，不做单条删除
2026-11-29 D69：导入队列加「失败重试」、历史加「单条删除」——后端 `demo/server.py` 新增 `DELETE /api/history/{role}/{eid}`（找到返回 `{"ok":true,"removed":1}`，找不到 404「记录不存在」，未知 role 400）；前端 `demo/index.html` 的 `impRender()` 对失败条目渲染「重试」按钮并挂事件委托（把该条重设回「等待」后用同一个 File 对象重跑 `impProcess`），三个抽屉对 `type==='import'` 的记录渲染「从历史删除」按钮（confirm → DELETE 单条 → 从 `DATA[role].samples` 移除 → recount → 重渲染 → 关抽屉 → toast）；实测：关掉服务导入 clean-09.md 得「失败：连不上本地服务 2.0s 重试」，重启服务后点重试变成「自动放行 3.0s」、行数 50→51、历史 1 条；导入 clean-08.md 后在抽屉点「从历史删除」，行数 51→50、导入行 0、`/api/history/invoice` 由 1 变 0、抽屉自动收起；另修正本机 8000 端口曾运行旧 `server.py`（`/api/history` 返回 404）的问题，已用最新代码重启
2026-11-29 D73：导入区按钮重做——原来「选择文件」「选择文件夹」实测样式完全相同（均 12px／透明底／同描边／26px 高／字重 400），用户分不清主次；改为「导入文件」白底黑字主按钮（30px、字重 500、上传图标）+「或」+「整个文件夹」无边框次按钮（文字降为 var(--t2)、文件夹图标），两者带 title 悬浮说明；说明拆成标题行与动作行两排（原来一行被截断成「…或」）；三台同构替换，旧文案 0 处残留；回放模式禁用文案同步换结构；保留 `.btn-sm` 基类以不破坏 `$$('.drop .btn-sm')` 的点击绑定（打桩验证点击仍命中 input.click 一次）
2026-11-29 D74：收掉导入区三处不协调——删除发票台右上角与导入区重复的主按钮 `#invImportTop`（原为 `btn primary`「导入发票」，与「导入文件」干同一件事）及其实例处理器；「清空」改名「清空队列」并与「清空历史」一起改为 `.drop-sum .linkbtn` 文字链（无边框、12px、var(--t2)、hover 变白加下划线）；队列为空且历史为 0 时整行隐藏，队列为空但有历史时显示「队列为空 · 本地历史 N 条」
2026-11-29 D75：修复 D74 引入的回归——「清空历史」事件委托原写 `closest('button.btn-sm')`，而按钮 class 已改为 `linkbtn`，导致点击无效（实测点完 `/api/history/invoice` 仍 4 条）；改为 `closest('[data-clearhistory]')` 后复测：历史 4 → 0、汇总行隐藏、标签回到 全部 50、toast「已清空本地历史 4 条」；单文件导入后汇总显示「已处理 1/1 · 自动 1 · 本地历史 1 条 清空队列 清空历史」
2026-11-29 D77：首页响应加禁用缓存——`GET /` 的 `FileResponse` 增 `headers={"Cache-Control": "no-store, must-revalidate", "Pragma": "no-cache"}`；起因是服务端已是新版页面（`curl .../ | grep -c "导入文件"` 为 4、`选择文件夹` 为 0）而用户浏览器仍显示旧界面，实测响应头原先只有 etag/last-modified；改后 `curl -D -` 可见上述两行头
2026-11-29 D78：导入区两个按钮统一外观——用户否掉上一版的主次设计（白底主按钮 + 灰字次按钮），改为同款：`.btn-sm.act` 统一 30px 高、12px/400、`var(--t1)` 文字、透明底、1px `var(--line)` 描边、hover 只变描边色，保留各自图标；实测两个按钮 computed style 除宽度（94 / 106，因字数不同）外完全一致；删除 `btn-sm primary` 与 `btn-sm link` 两套规则
2026-11-29 D80：导入区两个按钮改白底——用户要求「两个都是白色」，`.btn-sm.act` 由透明底细边框改为白底黑字（`background:var(--t1)`、`color:#0A0A0B`、字重 500、hover 变纯白、active 变 #EDEDED），两按钮外观完全一致只差图标与文字；实测 computed style 两者 bg 均 `rgb(250,250,250)`、color 均 `rgb(10,10,11)`、高 30px
2026-11-29 D81：导出按钮与清空链接改白——四处「导出 CSV」由 `class="btn"`（深底 #121214 + 白字 + 细描边）改为 `class="btn white"`（白底黑字、无描边、32px、字重 500），新增 `.btn.white` 三条规则；`.drop-sum .linkbtn`（清空队列 / 清空历史）由灰字 `rgb(154,154,160)` 改为白字 `var(--t1)`、hover 加下划线；实测导出仍正常：Playwright 点击 `#invExport` 得到 51 行 9 列 `发票号,销售方,购买方,不含税,税额,合计,状态,冲突,来源文件`，导入一行后变 52 行且汇总为「已处理 1/1 · 自动 0 · 需人工 1 · 失败 0 · 本地历史 2 条」
2026-12-04 D82：P0 加固，48 个单测全绿，变异测试 4/4 转红。补：令牌→操作人 RBAC、改判与确认落库并写审计、发票金额独立自洽校验、零元与 NaN 拦截、上传 5MB/zip 预算/多表如实告知、sqlite 跨进程限流、PII 最小化与 90 天留存、删除留痕。未做：JSON 单文件并发写（P1 换 Postgres）、静态加密（依赖磁盘/库级加密）。
- D83 P1 前两条（2026-12-04）：存储层换 SQLite（WAL + BEGIN IMMEDIATE），3 进程并发写 120 条零丢失；审计收敛为单源并加 GET /api/audit（admin）；新增 requirements.txt 精确锁版本、.github/workflows/ci.yml（Python 3.12 + 拒绝静默失败）、scripts/preflight.ps1（五项自查，实测 exit 0）。未做：熔断/异步队列/指标；多主机部署时换 Postgres 只需替换 demo/store.py。
- D84 CI 首跑修正（2026-12-04）：GitHub Actions 首次运行在 import server 阶段失败，根因是 requirements.txt 漏了 python-multipart（本机恰好全局装过）。补 python-multipart==0.0.32，并用 uv 新建干净 venv 只装 requirements 复跑通过。
- D85 稳定化（2026-12-04）：/api/health 不被慢请求阻塞的用例改为「2.0s 慢请求 + 1.0s 绝对上限 + 小于慢请求一半的相对断言」，连跑 5 次全绿，消除首次 0.531s 抖动导致的假红风险。
- D86 企业交付物（2026-12-04）：新增 MIT LICENSE、docs/OPS.md（含一次真实备份恢复演练的实测数字）、docs/ADMIN.md；脱敏网关（单向打码，金额不打）与 usage 计量（/api/usage，admin）在此前两轮已完成。
- D87 合规与计量三件（2026-12-04）：①脱敏网关 demo/redact.py（身份证/手机号/邮箱/账号/纳税人识别号/姓名，单向打码，金额与业务目标字段不打；ticket 与 resume 都生效，误伤测试 `客户反映问题` 通过）；②用量计量 store.usage 表 + GET /api/usage（admin），provider 不回传时记 usage_missing 而不是记 0；③企业交付物 MIT LICENSE、docs/OPS.md（含 2026-12-04 真实备份恢复演练：32.0KB / 5 条记录 / 备份 5.5ms / 恢复 7.9ms / 校验 5-5、1-1）、docs/ADMIN.md。未做：静态加密（待定 SQLCipher 或加密卷）、SSO/OIDC。
- D88 可观测与熔断（2026-12-04）：demo/metrics.py 手写 Prometheus 文本渲染（# TYPE / 直方图分桶 / 标签转义 / 渲染幂等），HTTP 中间件按路径模板计数防标签爆炸，LLM 调用打点 calls/failures/duration，GET /metrics 无鉴权但 health 回显 metrics:on；结构化 JSON 日志落 demo/data/logs/app.jsonl 且写失败不影响请求；demo/breaker.py 三态熔断（岗位级隔离，注入时钟，半开只放一个探测），断开期间实测 chat 调用次数不增加，503 带 Retry-After。测试 82 → 90。
- D89 数据层转 PostgreSQL（2026-12-04）：demo/store.py 双后端（DECIDEKIT_DB 以 postgres 开头走 psycopg + threading.local，否则 SQLite+WAL），占位符 ?→%s 适配、GREATEST 替代 max、IDENTITY 主键；改判改乐观锁（version 由 records.version+1 自增、WHERE 版本匹配、冲突 409 且不写审计）。实测：SQLite 99 测试 OK(跳过 5 个 PG 专属)、PG 99 测试全 OK；并发三进程同 expected_version 改判 → 1 个 200、2 个 409；变异去掉 WHERE 版本匹配 → 测试红（[200,200,200] vs [200,409,409]），变异把 +1 改回 excluded.version → 新测试红（1 != 2）。
- D90 静态加密门禁（2026-12-04）：demo/volenc.py 三态检测（Windows BitLocker / Linux dm-crypt，检测不到归 unknown 不归 plain）；DECIDEKIT_REQUIRE_ENCRYPTED_VOLUME=1 时 plain 与 unknown 都拒绝启动（exit 2），ACK=1 可显式放行并记 WARNING + health 标 acked；/api/health 增 volumeEncryption 字段。实测：无 ACK → exit 2；ACK=1 → exit 0 且日志 WARNING；未启用门禁时检测函数调用次数 0；105 测试 OK。文档写明只做卷级加密、不防已获系统权限的进程。
- D91 现场演示脚本与 SLA（2026-12-04）：scripts/demo_check.py 自起服务跑 7 项真实验收（health 字段 / metrics / 401 / viewer 403 / 6MB→413 实测 52ms / 限流 429+retry-after / 加密门禁 exit 2），正向 7/7、exit 0；死端口反向 6 FAIL、无 traceback、exit 1，跑完不留临时文件。docs/SLA.md 一页六节，每条承诺挂可执行验法，不承诺可用性百分比与模型准确率。
- D92 修复 P1：PII 落盘（2026-12-04）：_history_append 在写入前强制执行 redact_for（幂等已验证），不再依赖调用方传已脱敏文本；records.payload.text 只存脱敏后最多 2000 字，另记 text_redacted；父侧探针直接调用传原文 → 手机/身份证/邮箱/姓名全部不落库，业务字段保留，库文件字节 grep 手机号 = 0；测试 111 → 113。
- D93 修复 P2/P3：文档口径与凭据外置（2026-12-04）：server 行数/端点 405/9 → 1,233/13；README 断言 2,259 = 1,859 javascript + 400 is-json；全量成本标注未实测（原「约 9 元」无依据）；UI 单批 200 → 30（与服务端限流一致，6 处）；10 个 route 文件的 BASE_URL/API_KEY 改读 DECIDEKIT_GATEWAY_URL/KEY，默认值不变；OPS 增网关凭据小节并记 tokens.json 明文为已知缺口。
- D94 默认端口 8000 → 8317（2026-12-04）：8000 被本机另一项目占用（netstat 实测 LISTENING pid 21412）。start.ps1 改为读 DECIDEKIT_PORT（默认 8317）并全用 $Port；docs/ADMIN.md、docs/OPS.md、docs/项目总览.md 的示例地址同步改为 8317。前端无需改动：index.html 用 `location.protocol === 'file:' ? null : ''` 走同源相对路径，换端口天然可用（此前「12 处写死 URL」的判断有误，那 12 个 8000 是 unit_price/qty 业务数据）。
- D95 端口 8317 与连接状态徽章（2026-12-04）：默认端口 8000→8317（8000 被本机另一项目占用，netstat LISTENING pid 21412），start.ps1 读 DECIDEKIT_PORT 并全用 $Port，文档示例地址同步；前端本来就是同源相对路径（`location.protocol === 'file:' ? null : ''`），换端口无需改代码——此前「12 处写死 URL」属误判，那 12 个 8000 是 unit_price/qty 业务数据。侧栏徽章改为由 /api/health 结果驱动：在线 `在线 · 实时数据`，失败或 file:// 打开 `回放数据 · 真跑未接`（DOM 实测两态均正确）。测试 113。
- D96 复核可看原件（2026-12-04）：上传的原始文件按内容寻址落盘 demo/data/uploads/<sha16>.<ext>（去重），记录增 doc_sha/doc_name/doc_mime/doc_bytes；新增 GET /api/doc/{role}/{eid}（inline，MIME 按后缀兜底），每次成功读取写 doc_view 审计；删除与过期清理连带删文件（删失败只记日志）；抽屉顶部增「原件」块（图片/PDF 内嵌，其它给下载）。实测下载 md5 与源文件一致、122 测试 OK。uploads/ 已进 .gitignore（原件含 PII，绝不入库）。
- D97 复核链路版本号修正（2026-12-04）：_regrade 删除自算 version（它让版本一次跳两格并污染 payload），改为 upsert 后从库回读；实测 V0→V0+1 且响应与库一致，payload 无 version 键。
- D98 CI 修复（2026-12-04）：新增的 DocOriginalTest 6 条用例原用 fastapi.testclient，CI 无 httpx2 → 6 条全 ERROR（run 47623691858，两个 job 均失败）。改为直接调用 _save_original / api_doc 等函数、用 FileResponse.path 读字节比对，不再依赖任何 HTTP 客户端；testclient/httpx 引用数 0，122 测试本机 OK。教训：本机绿不等于 CI 绿，必须用只装 requirements 的干净 venv 验一遍。
- D99 抽屉内联查看原件（2026-12-04）：新增 GET /api/doc/{role}/{eid}/view 返回 {kind,text,truncated,note}——md/txt/csv/json/log/docx/xlsx 一律返回可直接显示的纯文本（docx/xlsx 复用 ingest 的解析，note 注明「格式不保留」），pdf/image 仍走 /api/doc 内嵌，老记录无 doc_sha 时 kind=none；text 上限 200000 字符并给 truncated 标记；成功调用写 doc_view 审计。前端用 textContent 渲染 <pre>（禁 innerHTML），下载降为次要入口。实测 kind=text/len=800，样式 bg=rgb(23,23,26)/color=rgb(250,250,250)/pre-wrap，127 测试 OK。修了一处白底白字：原件 <pre> 原本 background 247 配 color 250，内容在 DOM 里但肉眼是空白。
- D100 PDF 导入（2026-12-04）：SUPPORTED 加 .pdf，pypdf==7.2.0 锁版；逐页 extract_text 拼接，页间换行；无文本层（strip 后 <20 字符）明确报「可能是扫描件，请改用电子发票或先 OCR」，加密/损坏报「无法打开」，>200 页拒绝；meta 返回 pages/text_pages。实测自制 802 字节单页 PDF：kind=pdf、pages=1、text_pages=1，/api/doc 返回 application/pdf，抽屉内 <embed> 直接渲染发票正文；132 测试 OK。
- D101 修假绿测试 HistorySelfHealTest（2026-12-04）：CI run 47628584495 上 test-sqlite 红 / test-postgres 绿，报 IndexError（history 返回空列表）。根因两条——迁移函数只在 startup 事件里跑，测试不启动应用，旧 JSON 从未导入；且夹具 created_at=2026-01-01 早于 90 天留存期，api_history 读前先 purge，即使导入也会被删。改法：setUp 写完 JSON 后直调 server._migrate_history()，夹具改用当前时间并注释说明原因，补三条断言（库里有 imp-old、json 已改名 .migrated、源文件不存在）。父侧变异验证：去掉迁移调用 → 红；迁移里 upsert 改 pass → 红。单跑 OK，全量 132 tests OK。
- D102 修模块身份重复（2026-12-04）：demo.server 与测试各自把 demo/ 塞进 sys.path 后 import store，同时又存在 demo.store，Python 里出现两个独立模块对象，store.DB_PATH 有两份——测试改的是自己那份，服务用的那份仍指向 demo/data/decidekit.db，导致跑测试时真实记录被 purge 删除（审计里两条 purge 各 removed:1，3 条记录只剩 1 条），还触发了一次真实的 import-history 迁移。修法：demo 变成真包（新增 demo/__init__.py），目录内模块全部改相对导入，scripts 改 from demo import ...，测试统一 from demo import server, store，tests_unit/__init__.py 在导入任何模块前把 DECIDEKIT_DB 指到临时目录。顺带修 upsert_record 插入时不写 updated_at 的问题（接口曾返回 created_at/updated_at 均为 null）。新增 3 个回归测试（模块唯一、测试期默认库不是仓库库、插入写两个时间戳）。实测 135 测试 OK，跑测试前后 records 均为 2 条，数据无损。
- D103 启动脚本跳到前台 + 中文发票样例（2026-12-05）：start.ps1 改为三分支（Test-OurApp 判占用者 / 端口被别人占则明确报错不打开页面 / 空闲则独立 opener 进程轮询 health 后开浏览器），Focus-Browser 只认 chrome/msedge/chromium/firefox/brave 进程、用页面独有的「评测台」匹配窗口、失败重试 3 次。上一版按标题匹配抓到标题同为 decide-kit 的文件资源管理器窗口，导致「标签开了但窗口不激活」。新增 demo/test_start.ps1 五项（含 4-A 浏览器窗口存在、4-B 前台是浏览器页面，人正在操作时 4-B 记 SKIP）。另加 scripts/make_demo_invoice_pdf.py（HTML→LibreOffice 无头转 PDF，字体自动嵌入）+ samples/invoice/test/demo-vat-invoice.pdf（100,811 字节、中文增值税发票版式、公司税号金额全为虚构）+ 一条用该样例锁 PDF 抽取的测试。
