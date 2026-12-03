"""D8b 路线 B（invoice-clean）：先做确定性正则清洗，再把清洗后文本交给模型抽取。

清洗全部是本地字符串处理，不调用任何模型：
  1) 全角转半角（Unicode NFKC：０１２→012、，→,、（→(、％→%、￥→¥）
  2) 合并被换行切断的 8 位发票号（「0187\n3452」→「01873452」）
  3) 删除竖线（| ｜）与多余空格（行内连续空白压成一个，行尾空白去掉）
  4) 连续 2 个以上的 # 替换为未知标记 [未知]

保留给模型处理的噪声：项目行错位、合计被遮挡、多张发票同页、红字负数。
模型请求姿势与 routes/invoice_a.py 完全一致。

清洗函数可单独调用：clean_ocr(text) -> str
命令行：python routes/invoice_b.py --clean samples/invoice/test/edge-02.md
"""
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from invoice_a import (  # noqa: E402
    PROMPT_PATH,
    PLACEHOLDER,
    SAMPLE_DIR,
    chat,
    extract_ocr,
    read_sample_file,
    _read_input,
)

PROMPT_PATH = PROMPT_PATH.parent / "invoice_b.txt"

# 8 位发票号内部允许被换行/空格切断，但匹配不能吞掉末位数字之后的换行
INVOICE_NO_RE = re.compile(
    r"(发票号码|发票号)([^\S\n]*[:：]?[^\S\n]*)(\d(?:[^\S\n]*(?:\n[^\S\n]*)?\d){7})"
)
MASK_RE = re.compile(r"#{2,}")
BAR_RE = re.compile(r"[|｜]")
INLINE_WS_RE = re.compile(r"[^\S\n]+")
BLANK_RUN_RE = re.compile(r"\n{3,}")


def _join_invoice_no(m: re.Match) -> str:
    digits = re.sub(r"\s+", "", m.group(3))
    return m.group(1) + m.group(2) + digits


def clean_ocr(text: str) -> str:
    """对 OCR 文本做确定性清洗；幂等，可单独调用。"""
    t = extract_ocr(text)
    t = unicodedata.normalize("NFKC", t)
    t = INVOICE_NO_RE.sub(_join_invoice_no, t)
    t = BAR_RE.sub("", t)
    t = MASK_RE.sub("[未知]", t)
    t = INLINE_WS_RE.sub(" ", t)
    lines = [ln.strip() for ln in t.split("\n")]
    t = "\n".join(lines)
    t = BLANK_RUN_RE.sub("\n\n", t)
    return t.strip()


def load_clean(prompt: str, vars_: dict) -> str:
    sample = str(vars_.get("sample") or "").strip()
    raw = None
    if sample:
        try:
            raw = read_sample_file(sample)
        except OSError:
            raw = None
    if raw is None:
        raw = vars_.get("invoice")
    if not raw:
        raw = prompt
    return clean_ocr(raw)


def build_prompt(prompt: str, vars_: dict) -> str:
    try:
        template = PROMPT_PATH.read_text(encoding="utf-8")
    except OSError:
        return prompt
    if PLACEHOLDER not in template:
        return prompt
    return template.replace(PLACEHOLDER, load_clean(prompt, vars_))


def run(prompt: str, vars_) -> str:
    return chat(build_prompt(prompt, vars_))


def call_api(prompt, options=None, context=None):
    vars_ = (context or {}).get("vars", {}) or {}
    try:
        return {"output": run(prompt, vars_)}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) >= 3 and sys.argv[1] == "--clean":
        path = Path(sys.argv[2])
        if not path.is_absolute():
            path = SAMPLE_DIR / path
        text = path.read_text(encoding="utf-8-sig")
        sys.stdout.write(clean_ocr(text) + "\n")
        return 0
    p, v = _read_input()
    try:
        sys.stdout.write(run(p, v))
    except Exception as e:  # noqa: BLE001
        sys.stdout.write("PROVIDER_ERROR: " + str(e))
    return 0


if __name__ == "__main__":
    sys.exit(main())
