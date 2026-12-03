"""D3c 路线 A2：单段式 + 风险分级口径（校准版）。

逻辑与 contract_a.py 完全相同（一次网关调用，透传 promptfoo 渲染后的 prompt），
唯一差别：在 prompt 的输出规则之前原样插入「风险分级口径」。
不修改 contract_a.py / prompts/contract_a.txt，仅在运行时插入。
"""
import json  # noqa: F401
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from contract_a import chat, _read_input  # noqa: E402

CALIB = """风险分级口径（定级前必须逐条自查）：
- high：按通常商业常识即会让我方承担显著且明显不合理的不利后果。典型情形：自动续期且我方无简便退出方式、单方调价且无上限、争议排他由对方所在地法院管辖、保密义务永久无期限、违约金或赔偿责任无上限、验收标准以对方主观满意为准、竞业限制不给补偿。
- medium：对我方不利但属行业常见做法，且尚有谈判空间。例如常规比例预付款、双方对等的违约金、通知期偏短、责任上限等于合同总额。
- low / none：双方对等，或对我方无明显不利。
判定纪律：只有明确命中 high 情形才判 high；行业惯例条款、双方对等条款一律不得判 high；条款本身合法且对等时不得因为“存在风险可能性”而升级。若全篇没有 high 情形，verdict 必须以「未发现重大风险」开头。
"""

# 输出规则起始锚点（按优先级）；都找不到则插在“合同全文如下：”之前
ANCHORS = ["你可以在内部按任何方式思考", "最终输出必须严格遵守以下规则", "输出规则", "合同全文如下："]


def insert_calib(prompt: str) -> str:
    for a in ANCHORS:
        i = prompt.find(a)
        if i >= 0:
            return prompt[:i] + CALIB + "\n" + prompt[i:]
    return CALIB + "\n" + prompt


def run(prompt: str, vars_: dict) -> str:
    return chat(insert_calib(prompt))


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
