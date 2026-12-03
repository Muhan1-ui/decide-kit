# D31 表格场景输出截断诊断

数据源：`report/d13-sheet-r{1,2,3}.json`、`report/d24-sheet-r{1,2,3}.json`，共 6 份、360 个 case-run（每份 60：30 样本 × route-a/route-b 各 1 次）。
分析全部基于已有 JSON 与本机网关的 3 次对照请求；未改任何代码、样本、测试与其它 report。

> 先给一个与任务前提不一致的发现：360 个 case-run 中 JSON 解析失败共 **3** 个，但其中只有 **2** 个是真截断（结尾停在字符串中间）；`d24-sheet-r3` 的 `clean-10` 是**全角冒号**导致的语法错误，输出本身是完整收尾的。下面把两者分开统计，不合并成「3 次截断」。

---

## 一、截断统计表（按路线 × 轮次）

每个文件 60 个 case-run：route-a 30、route-b 30。

| 数据文件 | 轮次 | route-a JSON 解析失败 | route-b JSON 解析失败 | 该文件合计 |
|---|---|---:|---:|---:|
| `report/d13-sheet-r1.json` | r1 | 0 / 30 | 0 / 30 | 0 / 60 |
| `report/d13-sheet-r2.json` | r2 | 1 / 30 | 0 / 30 | 1 / 60 |
| `report/d13-sheet-r3.json` | r3 | 1 / 30 | 0 / 30 | 1 / 60 |
| `report/d24-sheet-r1.json` | r1 | 0 / 30 | 0 / 30 | 0 / 60 |
| `report/d24-sheet-r2.json` | r2 | 0 / 30 | 0 / 30 | 0 / 60 |
| `report/d24-sheet-r3.json` | r3 | 1 / 30 | 0 / 30 | 1 / 60 |
| **合计** | | **3 / 180** | **0 / 180** | **3 / 360** |

按轮次汇总：r1 = 0 / 120，r2 = 1 / 120，r3 = 2 / 120。失败全部落在 route-a。

逐例明细：

| 文件 | 样本 | 输出字符数 | UTF-8 字节数 | Python `json.loads` 报错 | 断言层（JS）报错 | 性质 |
|---|---|---:|---:|---|---|---|
| `d13-sheet-r2` | clean-10.md | 2062 | 2892 | `Unterminated string starting at: line 1 column 2056 (char 2055)` | `Unterminated string in JSON at position 2062 (line 1 column 2063)` | 真截断 |
| `d13-sheet-r3` | clean-10.md | 2128 | 3122 | `Unterminated string starting at: line 1 column 2127 (char 2126)` | `Unterminated string in JSON at position 2128 (line 1 column 2129)` | 真截断 |
| `d24-sheet-r3` | clean-10.md | 2102 | 3210 | `Expecting ':' delimiter: line 1 column 465 (char 464)` | `Expected ':' after property name in JSON at position 464 (line 1 column 465)` | 语法错误，**非截断** |

两条真截断的断点位置：

- `d13-sheet-r2` 结尾：`…{"row":16,"column` —— 停在 `changes` 数组第 17 个条目的键名中间；`"rows"` 数组已完整闭合（`],"changes":` 存在）。
- `d13-sheet-r3` 结尾：`…{"row":15,"column":"金额(元)","from":"1` —— 停在 `changes` 第 16 个条目的字符串值中间；`"rows"` 数组同样已闭合。

`d24-sheet-r3` 第 464 个字符是 **U+FF1A（全角冒号 `：`）**，出现在 `"金额(元)"："-760"` 的键值分隔处；该输出之后还继续了 1600 多字符，并以 `…"rules":[…]]}` 正常结尾。断言层报的 position=464 指向第一个非法字符，不是末尾。

另有 15 个 route-b / route-a 失败属于 GT 断言失败（`GT 期望值未出现在任何单元格`），不是 JSON 解析问题；360 个 case-run 的失败总数是 18，其中 JSON 解析失败 3。

---

## 二、长度分布 + 截断点位置

对 route-a 的 177 个成功输出（180 减去 3 个解析失败）按字符数排序：

| 指标 | 字符数 |
|---|---:|
| 最小 | 1289 |
| P10 | 1420 |
| 中位（第 89/177） | 1973 |
| P90 | 3308 |
| 最大 | 4059 |

三个失败输出的长度在成功分布中的位置：

| 失败输出 | 字符数 | 比它短的成功输出 | 百分位 |
|---|---:|---:|---:|
| `d13-sheet-r2` clean-10 | 2062 | 106 / 177 | ≈ 60% |
| `d24-sheet-r3` clean-10 | 2102 | 108 / 177 | ≈ 61% |
| `d13-sheet-r3` clean-10 | 2128 | 108 / 177 | ≈ 61% |

结论：失败点落在分布的**中部**，不是长尾。route-a 有 69 个成功输出比它们更长，最长 4059 字符仍正常解析。

同一 `clean-10` 样本的 6 次 route-a 运行对比更直接：

| 运行 | 输出字符数 | 解析 |
|---|---:|---|
| `d13-r1` | 2361 | 通过 |
| `d13-r2` | 2062 | 截断 |
| `d13-r3` | 2128 | 截断 |
| `d24-r1` | 2733 | 通过 |
| `d24-r2` | 3007 | 通过 |
| `d24-r3` | 2102 | 全角冒号语法错误 |

截断发生在 2062 / 2128，而该样本三次成功输出为 2361 / 2733 / 3007 —— 截断长度**短于**同题的完整输出。因此「输出太长被上限切断」不成立。

补充：旧缺陷的 730/741 字符特征本轮未复现。route-a 全部 180 个输出（含失败）最短 1289 字符，700–780 区间没有任何样本。

---

## 三、样本聚合（是否集中）

按样本名聚合 JSON 解析失败次数（每个样本共 12 次运行：2 条路线 × 3 轮 × d13/d24 两个批次）：

| 样本 | JSON 解析失败次数 | 该样本运行总数 |
|---|---:|---:|
| clean-10.md | 3 | 12 |
| 其余 29 个样本 | 0 | 348 |

只看 route-a：clean-10 为 3 / 6，其余 29 个样本为 0 / 174。

结论：**高度集中**，不是随机散布；而且集中在同一个样本、同一条路线的同一个位置（`changes` 数组尾部）。注意其中 `d24-r3` 是另一种失败形态（语法错误），若只算真截断，则是「clean-10 的 route-a 在 6 次里截断 2 次」。

---

## 四、provider 是否回传 finish_reason

**报告 JSON 里没有回传。**

证据：

1. 360 / 360 个 case 的 `response` 对象只有两个键：`output`、`cached`。没有 `raw`、`providerResponse`、`metadata.finish_reason`。
2. 360 / 360 个 case 的 `tokenUsage.completion` 均为 `0`，`tokenUsage.total` 为 `0`（`numRequests` 为 1）。promptfoo 的 `completion_tokens` 统计同样缺失。
3. 在 6 份 JSON 中检索 `finish_reason|stop_reason|providerResponse|completion_tokens`，**零匹配**。

但「未回传」不等于「网关没给」。第六节的对照请求证明网关本身会返回 `finish_reason` 与完整 `usage`；是 `routes/sheet_a.py` 只取走了 `content`（见第五节第 48 行），丢弃了其余字段，所以结果文件里不可见。

---

## 五、代码审计（`routes/sheet_a.py`，只读）

与输出长度相关的设置与代码原文：

**`routes/sheet_a.py:17-21`** —— 网关地址与超时：

```python
BASE_URL = "http://127.0.0.1:3425/v1/chat/completions"
API_KEY = "magpie"
MODEL = "workbuddy/deepseek-v4.1-flash"
TIMEOUT = 180
PLACEHOLDER = "{{table}}"
```

**`routes/sheet_a.py:26-32`** —— 请求体：`max_tokens` 为 8000；非流式（没有 `stream` 字段）；`temperature` 为 0：

```python
    body = {
        "model": MODEL,
        "messages": [{"role": "user", "content": content}],
        "max_tokens": 8000,
        "temperature": 0,
        "reasoning_effort": "none",
    }
```

**`routes/sheet_a.py:46-48`** —— 一次性读完整个响应体，只取 `content`：

```python
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            return payload["choices"][0]["message"]["content"] or ""
```

**`routes/sheet_a.py:49-56`** —— 重试只针对 HTTP / 网络异常，成功拿到 content 后不再校验内容是否完整：

```python
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:500]
            last_err = f"HTTPError {e.code}: {detail}"
        except Exception as e:  # noqa: BLE001
            last_err = f"{type(e).__name__}: {e}"
        if attempt == 0:
            time.sleep(2)
    raise RuntimeError(last_err)
```

**`routes/sheet_a.py:68-70`** —— 读表格文件时是全量 `f.read()`，没有 `read(n)` 之类的截断：

```python
    if "\n" not in t and os.path.isfile(t):
        with open(t, encoding="utf-8") as f:
            return f.read()
```

审计判断：

- 全文没有 `[:741]`、`[:N]`、`read(n)`、`max_chars` 一类自写截断逻辑；`extract_table_block`（74-91 行）只处理输入表格，且本次 `vars.table` 存在，走的是 `read_table_var` 全量读取。
- 脚本是**非流式**调用，`resp.read()` 读取完整 HTTP body 后再 `json.loads`。如果 HTTP 响应体本身被切断，`json.loads(resp.read())` 会因外层 API JSON 不完整而抛异常，经两次尝试后 `raise RuntimeError`，promptfoo 记录到的会是 `PROVIDER_ERROR: ...`，而不是一段「格式合法的外层信封 + 内部 content 不完整」的输出。实际记录是后者，说明**外层信封完整**，不完整的只是 `message.content`。
- 第 48 行是 `finish_reason` / `usage` 在结果里缺失的直接原因：它只返回 content 字符串。
- 截断后没有针对「content 不是合法 JSON」的重试；第 35 行的 `range(2)` 只覆盖异常路径。

---

## 六、3 次对照实验

请求姿势与 `routes/sheet_a.py` 完全相同：同一 URL、`Authorization: Bearer magpie`、`model=workbuddy/deepseek-v4.1-flash`、`max_tokens=8000`、`temperature=0`、`reasoning_effort=none`、非流式。prompt 直接取 `report/d13-sheet-r2.json` 中 clean-10 / route-a 那条记录的 `prompt.raw`（1745 字符，已渲染、不含 `{{table}}` 占位符，与 `d24-sheet-r3` 的 prompt 哈希一致：`892cd0588306b3a0…`）。共发出 3 次请求，无重试。

| 次数 | finish_reason | completion_tokens | prompt_tokens | 输出字符数 | UTF-8 字节 | JSON 可解析 | 耗时 |
|---|---|---|---:|---:|---:|---:|---|---:|
| 1 | `stop` | 1277 | 1059 | 2804 | 4238 | 是 | 4.6 s |
| 2 | `stop` | 1201 | 1059 | 2685 | 3925 | 是 | 4.3 s |
| 3 | `stop` | 879 | 1059 | 1945 | 2949 | 是 | 3.6 s |

三次都是模型正常结束（`finish_reason=stop`）、usage 完整、输出长度 1945–2804 字符且 JSON 合法。作为对照，历史失败运行记录在 `latencyMs` 上的耗时是 75.3 s（`d13-r2`）与 70.6 s（`d13-r3`），而本次 3 次请求均在 5 秒内返回；失败发生时的网关/上游状态与现在不同，这一点无法从已有数据还原。

---

## 七、结论：截断发生在哪一层

### 可以排除的层

1. **断言层**：不是。断言只做 `JSON.parse` 并如实报错；`d13-r2` / `d13-r3` 的 `response.output` 本身就停在字符串中间，断言没有改写输出。
2. **脚本层（`routes/sheet_a.py`）**：不是。脚本无任何切片/限长代码；非流式读完整 body 后先解析外层信封，若 body 被截断会变成 `PROVIDER_ERROR` 而非部分 content。结果里出现的是格式合法的外层信封 + 不完整的 content。
3. **`max_tokens` 上限**：不是。设置是 8000；按本轮实测的字符/token 比（约 2.2 字符/token）估算，2062 / 2128 字符约合 900–1000 completion tokens，远低于 8000。对照实验第 1 次在 1277 tokens 时仍正常 `stop`。
4. **长度长尾**：不是。截断点在成功分布的 60% 分位；同一样本更长（2361–3007 字符）的输出都能完整返回。
5. **字节上限**：没有证据。两次真截断分别是 2892 与 3122 字节，不是同一整数边界。

### 无法区分的两种可能

剩下两种可能，现有证据不足以判定：

- **A. 模型侧提前结束**：上游在 `changes` 数组尾部停止生成，返回了 `finish_reason=stop`（或 `length`），网关原样透传 content。
- **B. 网关侧截断 content 后补全信封**：网关因内部超时/缓冲原因只回传了部分 content，但仍组装了合法的 `choices[0].message.content`。

两者的区别只能由**失败请求自身的 `finish_reason` 与 `usage.completion_tokens`** 来判定；而这两项在原始运行中被 `routes/sheet_a.py:48` 丢弃，promptfoo 结果文件里也没有留存，历史上也没有记录网关的 `X-Request-Id`。因此：

> **无法判定是模型层还是网关层。需要失败请求当时的原始 provider 响应（`finish_reason`、`usage.completion_tokens`）或网关访问日志（含请求 ID 与上游返回）才能确认。**

### 附带的两个判断

- `d24-sheet-r3` 的 clean-10 失败**不是截断**，是模型把键值分隔符写成了全角冒号（U+FF1A，position 464）。它与前两例应分开归因；把它计入「截断率」会高估截断频率。真实截断率是 **2 / 360（0.56%）**，route-a 为 **2 / 180（1.1%）**，clean-10 的 route-a 为 **2 / 6**。
- 旧缺陷的 730/741 字符特征本轮没有复现（全量最短 1289 字符），当前代码中也不存在与之相关的逻辑；本轮问题与旧缺陷不是同一现象。

### 若要继续定位，需要补的最小信息

1. 让 `routes/sheet_a.py` 在结果里保留 `finish_reason` 与 `usage`（属于改代码，本次未做）；
2. 或从本机网关 `127.0.0.1:3425` 的日志中取回 `d13-sheet-r2` / `d13-sheet-r3` 那两次 clean-10 请求的上游响应；
3. 若两者都拿不到，可复现性也有限：本次 3 次同姿势请求全部正常结束，说明该现象不是稳定触发的。
