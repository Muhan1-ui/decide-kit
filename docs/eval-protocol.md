# 跑批前检查单

每次跑 eval 前逐项打勾；任何一项不过，当次跑批结果只能记为「初测」，不得进决策表。

- [ ] **1. 网关探活返回 200**：Magpie 网关在线且鉴权可用，502/000 一律停跑。
  验证：`curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3425/v1/models -H "Authorization: Bearer $MAGPIE_KEY"`，必须是 `200`。
- [ ] **2. Node 26 在 PATH**：promptfoo 用本机 Node 26 跑，避免 npx 拉错运行时。
  验证：`node -v` 输出 `v26.` 开头，`which node` 指向预期安装路径，`npx promptfoo --version` 能打印版本号。
- [ ] **3. 不 export HTTPS_PROXY / HTTP_PROXY**：本机代理会劫持 localhost 请求，导致网关探活假失败或断流。
  验证：`env | grep -iE '^(https?|all)_proxy='` 必须无输出；若 shell profile 里设了，先 `unset HTTPS_PROXY HTTP_PROXY ALL_PROXY`。
- [ ] **4. provider 用自写脚本且带 reasoning.effort=none**：不用 `openai:chat:*` 直连，思考内容会混进 content。
  验证：promptfooconfig 的 `providers` 为 `file://routes/<场景>_<路线>.py`；`grep -n 'reasoning' routes/*.py` 能看到 `"effort": "none"`。
- [ ] **5. max_tokens ≥ 8000**：2000 会被 reasoning 吃光，表现为 502 empty reply。
  验证：`grep -n 'max_tokens' routes/*.py`，所有出现处数值 ≥ `8000`。
- [ ] **6. 跑批前判定已写死**：通过定义、判定阈值、可信度分级规则、kill criteria 四项写在对应 promptfooconfig 旁的 README 里，跑完不得改。
  验证：打开该 README，确认四项俱全、无 TODO/待定，且写明日期。
- [ ] **7. 样本量达下限**：clean ≥ 20、edge ≥ 5、adversarial ≥ 5，合计 ≥ 30；不足只能记初测。
  验证：`ls samples/<场景>/clean-*.txt | wc -l`（edge、adv 同理），与文件命名规则核对。
- [ ] **8. 跑批后断言三件套自检**：幂等、负向测试、组件计数缺一不可。
  验证：生成脚本连跑两次 `md5sum tests/<场景>.yaml` 相同；喂一份故意错的输出断言必须失败；`jq '[.results.results[].gradingResult.componentResults // [] | length] | min' report/<跑批>.json` 不为 0，且逐条 reason 非空（防 undefined 被判 pass）。
- [ ] **9. results json 落盘后独立解析核对**：不采信 agent 自述的通过数，一律从文件复算。
  验证：`jq '.results.stats' report/<跑批>.json`（或等价 python 脚本）复算 successes/failures/errors，与自述逐项对比，有差异以文件为准。
- [ ] **10. 成本与耗时落账**：durationMs、调用次数、按 `config/pricing.yaml` 折算的成本写入 PROGRESS.md；派活侧能读到 `total_cost_usd` 时另记一行。
  验证：检查 PROGRESS.md 当次条目，三个字段均有数值，无空白。
