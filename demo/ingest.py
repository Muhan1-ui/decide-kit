"""零依赖文件抽取：txt/md/csv/json/log 直接解码，docx/xlsx 用标准库 zipfile + 正则。

对外只有一个纯函数：

    extract(filename, data) -> (text, kind)

kind ∈ {"text", "docx", "xlsx"}。不支持的格式抛 ValueError，消息里直接写下一步怎么办。
本模块无副作用，不读写磁盘、不联网。
"""
import html
import io
import re
import sys
import zipfile

SUPPORTED = {
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".log", ".docx", ".xlsx",
}

MAX_CHARS = 60000

_IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".heic"}


def _truncate(text: str) -> str:
    if len(text) > MAX_CHARS:
        original = len(text)
        return text[:MAX_CHARS] + f"\n…（已截断，原文 {original} 字）"
    return text


def _clean(text: str) -> str:
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)          # 去掉样本文件里的 GT 注释
    text = re.sub(r"\n{3,}", "\n\n", text).strip()               # 压缩空行
    return text


def _decode_text(data: bytes) -> str:
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _docx_text(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            xml = zf.read("word/document.xml").decode("utf-8", errors="replace")
    except (zipfile.BadZipFile, KeyError, OSError) as e:
        raise ValueError(f"docx 解析失败：{e}") from e
    xml = xml.replace("</w:p>", "\n").replace("<w:tab/>", "\t")
    text = re.sub(r"<[^>]+>", "", xml)
    text = html.unescape(text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _xlsx_text(data: bytes) -> str:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as e:
        raise ValueError(f"xlsx 解析失败：{e}") from e
    try:
        names = zf.namelist()
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            sx = zf.read("xl/sharedStrings.xml").decode("utf-8", errors="replace")
            for si in re.findall(r"<si\b[^>]*>(.*?)</si>", sx, re.S):
                parts = re.findall(r"<t\b[^>]*>(.*?)</t>", si, re.S)
                shared.append(html.unescape("".join(parts)))

        if "xl/worksheets/sheet1.xml" in names:
            sheet = "xl/worksheets/sheet1.xml"
        else:
            cands = sorted(
                n for n in names
                if re.fullmatch(r"xl/worksheets/sheet[^/]*\.xml", n)
            )
            if not cands:
                raise KeyError("找不到工作表 sheet*.xml")
            sheet = cands[0]

        xml = zf.read(sheet).decode("utf-8", errors="replace")
    except (KeyError, OSError) as e:
        raise ValueError(f"xlsx 解析失败：{e}") from e
    finally:
        zf.close()

    lines = []
    for row in re.findall(r"<row\b[^>]*>(.*?)</row>", xml, re.S):
        cells = []
        for attrs, inner in re.findall(r"<c\b([^>]*)>(.*?)</c>", row, re.S):
            t_match = re.search(r'\bt\s*=\s*"([^"]*)"', attrs)
            ctype = t_match.group(1) if t_match else ""
            v_match = re.search(r"<v\b[^>]*>(.*?)</v>", inner, re.S)
            if ctype == "s" and v_match:
                try:
                    idx = int(v_match.group(1).strip())
                except ValueError:
                    idx = -1
                val = shared[idx] if 0 <= idx < len(shared) else ""
            elif v_match:
                val = html.unescape(v_match.group(1))
            else:
                is_match = re.search(r"<is\b[^>]*>(.*?)</is>", inner, re.S)
                val = (
                    html.unescape("".join(
                        re.findall(r"<t\b[^>]*>(.*?)</t>", is_match.group(1), re.S)
                    ))
                    if is_match else ""
                )
            cells.append(val.replace("\t", " ").replace("\r", "").replace("\n", " "))
        lines.append("\t".join(cells))
    return "\n".join(lines).strip()


def extract(filename: str, data: bytes) -> tuple[str, str]:
    """返回 (文本, 抽取方式)。抽取方式 ∈ {"text","docx","xlsx"}。"""
    name = filename or ""
    suffix = ("." + name.rsplit(".", 1)[1].lower()) if "." in name else ""

    if suffix not in SUPPORTED:
        if suffix == ".pdf":
            raise ValueError("PDF 需要先转文本：本界面不装第三方库，请另存为 .txt 或 .docx")
        if suffix in (".doc", ".xls"):
            raise ValueError("旧版 Office 格式不支持，请另存为 .docx / .xlsx")
        if suffix in _IMAGE_EXT:
            raise ValueError("图片需要 OCR，本界面未接 OCR 引擎，请提供文本")
        raise ValueError(
            f"不支持的文件类型 {suffix or '(无后缀)'}，支持 {', '.join(sorted(SUPPORTED))}"
        )

    if suffix == ".docx":
        text = _clean(_docx_text(data))
        if not text:
            raise ValueError("文件内容为空")
        return _truncate(text), "docx"

    if suffix == ".xlsx":
        text = _clean(_xlsx_text(data))
        if not text:
            raise ValueError("文件内容为空")
        return _truncate(text), "xlsx"

    text = _clean(_decode_text(data))
    if not text:
        raise ValueError("文件内容为空")
    return text, "text"


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python ingest.py <文件路径>")
        raise SystemExit(2)
    path = sys.argv[1]
    with open(path, "rb") as f:
        raw = f.read()
    body, how = extract(path, raw)
    print((len(body), how, body[:200]))
