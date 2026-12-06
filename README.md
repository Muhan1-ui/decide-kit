# decide-kit

一个办公场景的路线选型台：8 个场景，每个场景放 2 条都能实际部署的路线同台跑，同一批样本、同一套字段级断言，每条路线重复 3 轮，最后产出一张带可信度分级的决策表。判据不是「哪个回答看起来更好」，而是「哪条路线在固定样本上稳定过更多条」。

规模（2026-11-29 统一口径）：8 套测试配置，每场景 50 条样本，2 条路线 × 3 轮，主表共 **2,400 个 case-run**（8 × 50 × 2 × 3）。仓库现有样本文件 446 个（含 train 与语料；kb/gold 标注另计），`tests/` 下 2,259 条断言（其中 1,859 条 javascript 类型、400 条 is-json 类型），`routes/` 19 个 route 文件。

## 八个场景通过率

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

差值为 A − B（百分点）。

## 三条跨场景结论

**A. 抽取类任务两条路线差距 ≤13 点，且不稳定。** 表格 13.3、知识库 6.0、发票 −0.6（已打平）。**差值 5 点以内不选型，看成本与延迟。**

**B. 两段式/分步式路线几乎全线更差。** 合同 −22.0、会议 −40.0、简历 −15.3、表格 −13.3；唯一例外是周报 **+18.0**，原因是第二段承担了篇幅控制，不是「先抽再写」本身有效。

**C. 满分路线只能按成本选。** 工单 few-shot 150/150，质量维度已无信息量；同场景 kNN 62.0%，但中位延迟 0.04 秒 vs 9.54 秒、成本为 0，只能作零成本兜底或影子流量。

## 四个入口

| 入口 | 一句话 | 实测状态 |
|---|---|---|
| 评测台 | 8 个场景两条路线谁更稳，档位只描述稳定性不描述质量 | 汇总标签 全部 8 / 高 4 / 中 3 / 低 1，点击后按 A 路线定档筛表 |
| 财务 · 发票 | 50 张里 43 张全字段对得上，7 张要人看一眼 | 三堆 43 绿 / 7 黄 / 0 红；点黄堆进复核台，7 个字段可编辑，冲突说明由系统自己算 |
| 人事 · 简历 | 漏斗 24 建议面试 / 5 待定 / 21 不通过 | 三堆 45 绿 / 5 黄 / 0 红；支持「随机抽查 10%」从中挑误杀 |
| 客服 · 工单 | 七类自动归类，置信度低于 0.9 的进人工 | 七列看板 46 自动 / 4 待人工；点卡片可改判并移列 |

## 怎么跑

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

- 安装依赖：`python -m pip install -r requirements.txt`；若用 uv 建的虚拟环境没有 pip，改用 `uv pip install --python ./.venv/Scripts/python.exe -r requirements.txt`。
- 环境变量：`DECIDEKIT_*`（`AUTH` / `RETENTION_DAYS` / `DB` / `RATE_DB`）。
- 正式部署用 PostgreSQL：设置 `DECIDEKIT_DB=postgresql://…`；不设则用本地 SQLite（仅开发）。
- 数据默认落在 `demo/data/decidekit.db`（SQLite WAL），首次启动会把老的 `import-history.json` 自动迁移。

## 本仓库未包含

- `report/` 下的原始跑批结果 JSON 共 366MB 未入库（决策表每格数字均可从 `report/d38–d45-*.json` 复算，文件在本地保留）。
- `demo/data/import-history.json` 是本地运行时状态，未入库。

## 文档索引

- `docs/README.md` — 完整说明
- `docs/decision-table.md` — 八场景决策表
- `docs/failures.md` — 分场景失败归因
- `docs/项目总览.md` — 交付物清单
- `docs/一页纸.md` — 面试口述版
- `docs/eval-protocol.md` — 跑批检查单

## 交付文档

- 服务等级与验收标准：docs/SLA.md
- 运维手册（部署/备份/恢复/升级回滚）：docs/OPS.md
- 管理员手册（令牌/权限/留存/脱敏/审计）：docs/ADMIN.md
- 许可：MIT（见 LICENSE）
