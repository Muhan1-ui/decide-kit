"""送模前 PII 脱敏：纯函数、无副作用、单向打码、不回填。

金额是发票抽取的目标字段，打码会让任务做不成，因此只打非目标敏感串。
被打掉的都不是模型要输出的字段，所以不需要（也无法）回填。
"""
import re

# 顺序即优先级：长串先打，否则 18 位身份证会被 16–19 位账号或手机号规则切碎。
_ID_CARD = re.compile(r"(?<!\d)\d{17}[0-9Xx](?![0-9Xx])")
# 纳税人识别号：15/18/20 位大写字母数字混合串（必须同时含字母和数字）。
_TAX_ID = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(?=[A-Z0-9]*[A-Z])(?=[A-Z0-9]*\d)"
    r"(?:[A-Z0-9]{20}|[A-Z0-9]{18}|[A-Z0-9]{15})"
    r"(?![A-Za-z0-9])"
)
_ACCOUNT = re.compile(r"(?<!\d)\d{16,19}(?!\d)")
_PHONE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
# 简历首行姓名：文本开头 2–4 个汉字，后接空白或分隔符。
_NAME_LINE = re.compile("^[\\u4e00-\\u9fa5]{2,4}(?=[\\s，,、|｜])")
# “姓名：张三” / “Name: 张三” 形式，只替换值。
_NAME_FIELD = re.compile(
    "((?:姓名|Name)\\s*[:：]\\s*)([\\u4e00-\\u9fa5]{2,4})", re.IGNORECASE
)

# “联系人：李四”“客户: 王小明”形式；第 1 组是标签，只替换值。
_NAME_LABEL = re.compile(
    "((?:姓名|客户|联系人|申请人|候选人)\\s*[：:]\\s*)([\\u4e00-\\u9fa5]{2,4})"
)
# 无分隔符：“客户张三来电”。只有 2–3 个字后面紧跟业务动词时才当姓名，
# 这样“客户反映问题”“客户投诉处理慢”“联系人要求退货”里的动词不会被误打。
# 不维护百家姓：位置 + 上下文动词已够，识别不了的不打码，宁可漏也不误报。
_VERBS = "来电|反馈|投诉|表示|反映|要求|咨询|说|称|问|催"
_NAME_BEFORE_VERB = re.compile(
    "(客户|联系人|姓名)\\s*(?!%s)([\\u4e00-\\u9fa5]{2,3})(?=\\s*(?:%s))"
    % (_VERBS, _VERBS)
)

_NAME_WINDOW = 200  # 姓名只在简历前 200 字内识别，降低正文误伤


def _apply(pattern, repl, kind, text, count, kinds):
    text, n = pattern.subn(repl, text)
    if n:
        count += n
        if kind not in kinds:
            kinds.append(kind)
    return text, count


def redact_for(role: str, text: str) -> tuple[str, dict]:
    """返回 (脱敏后文本, {"count": N, "kinds": [...]})；role 决定专属规则。"""
    text = text or ""
    count, kinds = 0, []

    text, count = _apply(_ID_CARD, "[身份证]", "id_card", text, count, kinds)
    if role == "invoice":
        text, count = _apply(_TAX_ID, "[纳税人识别号]", "tax_id", text, count, kinds)
    text, count = _apply(_ACCOUNT, "[账号]", "bank_account", text, count, kinds)
    text, count = _apply(_PHONE, "[手机号]", "phone", text, count, kinds)
    text, count = _apply(_EMAIL, "[邮箱]", "email", text, count, kinds)

    if role in ("ticket", "resume"):
        text, count = _apply(_NAME_LABEL, r"\1[姓名]", "name", text, count, kinds)
        text, count = _apply(
            _NAME_BEFORE_VERB, r"\1[姓名]", "name", text, count, kinds
        )

    if role == "resume":
        head, tail = text[:_NAME_WINDOW], text[_NAME_WINDOW:]
        m = _NAME_LINE.match(head)
        if m:
            head = head[:m.start()] + "[姓名]" + head[m.end():]
            count += 1
            kinds.append("name")
        head, count = _apply(_NAME_FIELD, r"\1[姓名]", "name", head, count, kinds)
        text = head + tail

    return text, {"count": count, "kinds": kinds}
