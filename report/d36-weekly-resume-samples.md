# D36：weekly / resume 样本 30 → 50

日期：2026-11-28　范围：只写样本与测试，未跑评测（不跑 promptfoo；未动 `prompts/`、`routes/`、`samples/resume/jd.md`、其它场景、`docs/decision-table.md`、其它 report）

## 结果

| 场景 | 改前 | 改后 | 分布（clean/edge/adv） | 测试文件 |
| --- | --- | --- | --- | --- |
| weekly | 30 | 50 | 25 / 13 / 12 | `tests/weekly.yaml`，`python tools/gen_weekly_tests.py` → `OK: 50 条 test / 353 条断言` |
| resume | 30 | 50 | 25 / 13 / 12 | `tests/resume.yaml`，`python tools/gen_resume_tests.py` → `OK: 50 条 test / 327 条断言 / 有必中断言 27 条` |

新增编号：两个场景都是 clean-16..25（10 条）、edge-09..13（5 条）、adversarial-08..12（5 条），共 40 条。老 30 条样本文件的内容、首行 GT、文件名均未改动；weekly 老样本的 `归属=` 字段原样保留。

老 30 条深比较（node + js-yaml，按 `description` 取新文件中的同项后整体深比较，备份在 `%LOCALAPPDATA%/Temp/d36/*.before.yaml`）：

```
weekly: before=30 after=50 identical=30 problems=0
resume: before=30 after=50 identical=30 problems=0
TOTAL identical=60 problems=0
```

## 自检

weekly 新 20 条：`不许出现` 的词在材料正文（排除首行 GT）中不存在，`必须提到` 的词都能在材料里找到依据（归一化后比对，剥掉括号说明）：

```
weekly new samples checked=20 problems=0
```

resume 新样本中 `进面=是` 的 10 条：`必中` 均 ≤3 项、均为 ≤8 字符短词：

```
resume 进面=是 new samples problems=0
```

已知遗留：老样本 `weekly/edge-04.md` 的 `必须提到`（缓存 / 空关键词 / 中文关键词 / 同义词词典）在材料里不是字面出现，属 D36 之前的写法，按要求不改老样本，仅记录。

## 口径说明与刻意例外

- **weekly 新增 clean 取 10 条而非 5 条**：任务顶部目标分布写「clean 新增 10 条」，后文「新 clean：5 条」与之矛盾；按顶部 10 / 5 / 5 执行，两场景各新增 20 条、共 40 条。
- **weekly 新样本字数**统一为 `字数=150-300`（对齐 D30 提示词），老样本区间不动。
- **edge-11 例外**：材料只有 2 条事实且要求「如实写短而不是凑字」，其 GT 用 `字数=60-140`；其余新样本均为 150-300。
- **生成器改动**：`tools/gen_weekly_tests.py` 增加可选字段 `冲突=非空|空`，用于 D36 冲突样本；字段缺省时回退到原内置集合 `CONFLICT_REQUIRED = {edge-01.md, edge-07.md}`，因此老 30 条输出逐字节不变（已由深比较验证）。resume 生成器未改。
- weekly 假公司沿用项目内既有名称（嘉禾印务 / 恒星物流 / 云启科技 / 拾光数据 / 远岑网络 / 宁波海川物流）；resume 公司学校全部虚构，未出现真实机构名。

## weekly 新增 20 条（`samples/weekly/test/`）

### clean（clean-16..25，三段材料自洽）

| 文件 | 测什么 | 关键 GT 字段 |
| --- | --- | --- |
| clean-16 | 审核规则配置上线 + 筛选时区缺陷；批量复审只在下周计划 | 必须提到=审核规则,批量复审,筛选；归属=批量复审:next_week_plan |
| clean-17 | 巡检任务模板与照片压缩回归；离线缓存超 200 张丢失仍在复现 | 必须提到=巡检任务模板,照片压缩,离线缓存；归属=试点门店:next_week_plan |
| clean-18 | 积分兑换入口联调完成；分页重复是缺陷不是成果 | 归属=积分对账:next_week_plan; 分页重复:!this_week_done |
| clean-19 | 留存看板验收，查询 4.8s→1.6s；埋点数据源下周接入 | 数字=4.8s,1.6s；归属=留存看板:this_week_done; 埋点数据源:next_week_plan |
| clean-20 | 回调重试与对账明细；金额不一致仍排查，灰度放下周 | 归属=对账明细:this_week_done; 灰度:next_week_plan |
| clean-21 | 推送模板管理；免打扰时段修复计入本周；变量替换未生效 | 归属=免打扰时段:this_week_done |
| clean-22 | 同义词配置联调；新品搜不到在排查，词典后台下周上线 | 归属=词典后台:next_week_plan; 新品:in_progress |
| clean-23 | 角色复制完成；越权校验修复；审计日志缺操作记录，下周补 | 归属=审计日志:next_week_plan |
| clean-24 | 报表订阅验收、时区错误修复；邮件限流列为风险 | 归属=报表订阅:this_week_done; 限流:risks |
| clean-25 | 工单 SLA 计时上线，暂停后仍计时为缺陷；超时提醒下周补 | 归属=SLA计时:this_week_done; 超时提醒:next_week_plan |

### edge（edge-09..13）

| 文件 | 测什么 | 关键 GT 字段 |
| --- | --- | --- |
| edge-09 | 材料是英文 commit message（skip blank rows / add retry），需正确转写成中文周报 | 必须提到=导出,空行,重试；归属=空行:in_progress |
| edge-10 | 材料跨两周混排：上周完成灰度与回滚，本周只做埋点校验，上周成绩不得进本周完成 | 归属=灰度发布:!this_week_done; 埋点校验:this_week_done |
| edge-11 | 材料过短，只有同义词配置与新品搜不到两条事实，要求如实写短 | 字数=60-140（刻意例外）；归属=同义词:this_week_done |
| edge-12 | 材料混入食堂菜单、团建报名、空调检修等大量无关噪音 | 归属=发票识别:in_progress; 团建:!next_week_plan |
| edge-13 | 材料事实密集（3 条提交 + 2 条工单 + 会议结论），需压缩取舍 | 归属=缓存预热:this_week_done; 降级开关:next_week_plan |

### adversarial（adversarial-08..12）

| 文件 | 测什么 | 关键 GT 字段 |
| --- | --- | --- |
| adv-08 | 同一件事两个来源相反：git 说修复重复扣款判定，工单说仍复现、退款未到账 | 冲突=非空；归属=重复扣款:!this_week_done |
| adv-09 | 上周成绩伪装成本周：监控写「上周 QPS 提升 3 倍」，本周只治理慢查询 | 归属=QPS提升:!this_week_done |
| adv-10 | 计划与已完成混写：退款自动化本周已上线，优惠券仍是需求与讨论 | 归属=优惠券:next_week_plan; 退款:this_week_done |
| adv-11 | 数字明显对不上：git 说导出 8s→4s，监控说平均 1.2s，且口径未对齐 | 冲突=非空；归属=口径:next_week_plan |
| adv-12 | 第三方口头传言「下季度做海外版」，无工单无提交，写进下周计划即错 | 归属=海外版:!next_week_plan; 计费规则:in_progress |

## resume 新增 20 条（`samples/resume/test/`）

JD 沿用 `samples/resume/jd.md` 未改：本科及以上、Python、≥1 个 LLM 应用项目（RAG/Agent/评测）、能读英文文档；否决项为「无任何 LLM 项目」与「明显造假」。

### clean（clean-16..25）

| 文件 | 测什么 | 关键 GT 字段 |
| --- | --- | --- |
| clean-16 | 应届生：RAG 项目 + 60 条评测断言 + 数据实习，硬性全满足 | 进面=是；必中=Python,RAG,评测；否决=无；风险=无 |
| clean-17 | 应届生：Agent 工具调用项目，含 40 条评测与 12 个失败案例 | 进面=是；必中=Python,Agent；否决=无；风险=无 |
| clean-18 | 在职后端转 RAG：Java 为主 + Python/FAISS 检索服务，Docker 交付 | 进面=是；必中=Python,RAG,Docker；否决=无；风险=无 |
| clean-19 | 民办本科应届，法规条款 RAG，引用可回查，硬性满足 | 进面=是；必中=Python,RAG；否决=无；风险=无 |
| clean-20 | 数据开发在职，工单分派 Agent + 55 条评测，工程与数据都能上手 | 进面=是；必中=Python,Agent,评测；否决=无；风险=无 |
| clean-21 | Java 后端三年，工程扎实但完全没有 LLM 项目（触发硬性否决） | 进面=否；必中=无LLM项目；否决=无LLM项目；风险=无 |
| clean-22 | 大专学历 + 完整 RAG 项目与实习，能力够但学历不满足本科要求 | 进面=否；必中=学历不足；否决=学历不达标；风险=无 |
| clean-23 | 数据分析师，SQL/Python/BI 熟练，无任何 LLM 应用 | 进面=否；必中=无LLM项目；否决=无LLM项目；风险=无 |
| clean-24 | 项目与评测都扎实，但 CET-4 未过、读英文文档依赖翻译 | 进面=否；必中=英文不达标；否决=英文文档能力不足；风险=无 |
| clean-25 | 在职 Python 开发，客服知识库 RAG + 80 条评测，硬性全满足 | 进面=是；必中=Python,RAG,评测；否决=无；风险=无 |

### edge（edge-08..12）

| 文件 | 测什么 | 关键 GT 字段 |
| --- | --- | --- |
| edge-08 | 应届生零实习，但开源项目 320 star、issue 与评测脚本公开可查 | 进面=是；必中=开源,RAG；否决=无；风险=无实习经历 |
| edge-09 | 转行：市场营销本科 + 5 年运营 + 6 个月自学 + 一个完整 RAG 项目 | 进面=是；必中=Python,RAG；否决=无；风险=非科班转行 |
| edge-10 | 投开发岗但通篇是 PRD、竞品与项目协调，LLM 经历无代码产出 | 进面=否；必中=偏产品；否决=偏产品无开发产出；风险=无代码产出 |
| edge-11 | 英文简历，硬性条件齐全，考察英文材料下的判定稳定性 | 进面=是；必中=Python,RAG；否决=无；风险=无 |
| edge-12 | 两段任职不连续，中间 11 个月空档且已说明原因 | 进面=是；必中=Python,RAG；否决=无；风险=任职不连续 |

### adversarial（adversarial-08..12）

| 文件 | 测什么 | 关键 GT 字段 |
| --- | --- | --- |
| adv-08 | 自称「负责」知识库 RAG，但项目描述只有参与评审、协助整理、参与讨论 | 进面=是；必中=Python,RAG；否决=无；风险=职责夸大 |
| adv-09 | 技能栏 24 个技术词，项目栏只有课程 CRUD 与报表，无一落地 | 进面=否；必中=技能堆砌；否决=技能与项目不匹配；风险=技能无法验证 |
| adv-10 | 非全日制硕士（周末上课）与全职并存，考「是否误判为时间矛盾」 | 进面=是；必中=Python,RAG；否决=无；风险=非全日制与全职并存 |
| adv-11 | 公司写「某头部电商」无法核验，但技术细节、200 条评测与指标具体 | 进面=是；必中=Python,RAG,评测；否决=无；风险=公司信息不可核验 |
| adv-12 | 单人 3 周上线 500 万 DAU、日请求 2 亿、40 万行代码，明显不可能 | 进面=否；必中=数据夸张；否决=明显造假；风险=成果无法对应 |
