"""D2d 路线 B：真两段式自写 provider（两次网关调用）。

第一次：合同全文 -> 条款清单 JSON 数组 [{clause_id,title,quote}]（非法 JSON 允许重试一次）。
第二次：条款数组 -> 逐条 risk_level + reason，输出与路线 A 相同的最终 JSON 契约。

合同全文取自 vars.contract（promptfoo 已把 file:// 解析成文本）；若拿不到，
则从渲染后的 prompt 中“合同全文如下：”之后截取。
接入方式同 contract_a.py（exec 的 argv/stdin，或 python provider 的 call_api）。
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from contract_a import chat, _read_input  # noqa: E402

STAGE1_TMPL = """你是一名资深合同审查律师。请从头到尾通读下面的合同全文，把合同中的每一个条款逐条抽取出来。

输出规则（必须严格遵守）：
1. 只输出一个 JSON 数组，不要使用 markdown 代码块（不要 ```），不要输出任何解释文字、前言或结尾。
2. 数组元素格式固定为：{"clause_id": "C1", "title": "条款名", "quote": "原文摘录"}
3. clause_id 从 C1 开始依次编号。
4. 不得遗漏以下类型的条款（如合同中存在）：自动续期、价格调整、争议解决与管辖、违约责任、生效与期限。
5. 条款清单必须覆盖全文，包括写在文末的生效与期限条款；不要读到中途就停止。
6. quote 必须摘录合同原文，不得改写。

合同全文如下：
{contract}
"""

STAGE2_TMPL = """你是一名资深合同审查律师。下面是从一份合同中逐条抽取出的条款清单（JSON 数组，含 clause_id、title、quote 原文摘录）。请逐条判定风险等级并给出理由。

输出规则（必须严格遵守）：
1. 只输出一个 JSON 对象，不要使用 markdown 代码块（不要 ```），不要输出任何解释文字、前言或结尾。
2. JSON 结构固定如下：
{{
  "contract_type": "字符串，合同类型（根据条款内容判断）",
  "clauses": [
    {{"clause_id": "C1", "title": "条款名", "risk_level": "high|medium|low|none", "reason": "一句话理由，必须引用或转述原文"}}
  ],
  "verdict": "一句话总结，例如 未发现重大风险 或 发现 3 处高风险条款"
}}
3. clauses 必须与输入条款清单一一对应，保留原 clause_id 和 title，不得增删。
4. risk_level 只允许以下四个值之一：high、medium、low、none。不允许出现任何其他写法（例如 高、中、低、无、critical、High 等都不允许）。
5. reason 必须引用或转述该条款的 quote 原文。

条款清单如下：
{clauses}
"""

MARKER = "合同全文如下："


def get_contract(prompt: str, vars_: dict) -> str:
    c = vars_.get("contract") if isinstance(vars_, dict) else None
    if isinstance(c, str) and c.strip():
        if c.startswith("file://"):
            path = c[len("file://"):]
            with open(path, encoding="utf-8") as f:
                return f.read()
        return c
    if MARKER in prompt:
        return prompt.split(MARKER, 1)[1].strip()
    return prompt


def stage1(contract: str):
    """返回 (clauses_list, None) 或 (None, error_text)。非法 JSON 重试一次。"""
    prompt = STAGE1_TMPL.replace("{contract}", contract)
    last = None
    for _ in range(2):
        raw = chat(prompt)
        try:
            arr = json.loads(raw.strip())
            if isinstance(arr, list):
                return arr, None
            last = "STAGE1_NOT_ARRAY: " + raw
        except Exception as e:  # noqa: BLE001
            last = f"STAGE1_INVALID_JSON ({e}): " + raw
    return None, last


def run(prompt: str, vars_: dict) -> str:
    contract = get_contract(prompt, vars_)
    clauses, err = stage1(contract)
    if err is not None:
        return err
    p2 = STAGE2_TMPL.format(clauses=json.dumps(clauses, ensure_ascii=False, indent=1))
    return chat(p2)


def call_api(prompt, options=None, context=None):
    vars_ = (context or {}).get("vars", {}) or {}
    try:
        return {"output": run(prompt, vars_)}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    p, v = _read_input()
    try:
        sys.stdout.write(run(p, v))
    except Exception as e:  # noqa: BLE001
        sys.stdout.write("PROVIDER_ERROR: " + str(e))
