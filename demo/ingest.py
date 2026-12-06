"""文件抽取：txt/md/csv/json/log 直接解码，docx/xlsx 用标准库，pdf 用 pypdf。

对外只有一个纯函数：

    extract(filename, data) -> (text, kind, meta)

kind ∈ {"text", "docx", "xlsx", "pdf"}。meta 是附加信息 dict，xlsx 至少含
{"sheets_total": n, "sheets_read": 1}，pdf 含 {"pages": n, "text_pages": m}，
其它格式为 {}。
不支持的格式抛 ValueError，消息里直接写下一步怎么办。
本模块无副作用，不读写磁盘、不联网。
"""
import html
import io
import re
import sys
import zipfile

from pypdf import PdfReader

SUPPORTED = {
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".log", ".docx", ".xlsx",
    ".pdf",
}

MAX_CHARS = 60000
MAX_PDF_PAGES = 200
MIN_PDF_TEXT = 20   # 少于这个字符数按扫描件处理（无文本层）

# 解压预算：用 ZipInfo.file_size 累加，不解压就能判断，防 zip 炸弹。
MAX_UNZIPPED = 50 * 1024 * 1024
MAX_MEMBER = 20 * 1024 * 1024
MAX_MEMBERS = 2000

_IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".heic"}


def _check_zip_budget(zf: zipfile.ZipFile) -> None:
    infos = zf.infolist()
    if len(infos) > MAX_MEMBERS:
        raise ValueError(
            f"文件解压后过大（成员数 {len(infos)} 超过 {MAX_MEMBERS}），请确认是正常 Office 文档"
        )
    total = sum(i.file_size for i in infos)
    if total > MAX_UNZIPPED:
        raise ValueError(
            f"文件解压后过大（{total} 字节），请确认是正常 Office 文档"
        )
    for i in infos:
        if i.file_size > MAX_MEMBER:
            raise ValueError(
                f"文件解压后过大（单个成员 {i.filename} 解压后 {i.file_size} 字节），"
                "请确认是正常 Office 文档"
            )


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
            _check_zip_budget(zf)
            xml = zf.read("word/document.xml").decode("utf-8", errors="replace")
    except (zipfile.BadZipFile, KeyError, OSError) as e:
        raise ValueError(f"docx 解析失败：{e}") from e
    xml = xml.replace("</w:p>", "\n").replace("<w:tab/>", "\t")
    text = re.sub(r"<[^>]+>", "", xml)
    text = html.unescape(text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _xlsx_text(data: bytes) -> tuple[str, int]:
    """返回 (第一张工作表的文本, 实际工作表总数)。"""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as e:
        raise ValueError(f"xlsx 解析失败：{e}") from e
    try:
        _check_zip_budget(zf)
        names = zf.namelist()
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            sx = zf.read("xl/sharedStrings.xml").decode("utf-8", errors="replace")
            for si in re.findall(r"<si\b[^>]*>(.*?)</si>", sx, re.S):
                parts = re.findall(r"<t\b[^>]*>(.*?)</t>", si, re.S)
                shared.append(html.unescape("".join(parts)))

        cands = sorted(
            n for n in names
            if re.fullmatch(r"xl/worksheets/sheet[^/]*\.xml", n)
        )
        sheets_total = len(cands)
        if not cands:
            raise KeyError("找不到工作表 sheet*.xml")
        sheet = "xl/worksheets/sheet1.xml" if "xl/worksheets/sheet1.xml" in names else cands[0]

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
    return "\n".join(lines).strip(), sheets_total


def _pdf_text(data: bytes) -> tuple[str, int, int]:
    """返回 (拼接后的文本, 页数, 有文本层的页数)。pypdf 原始异常不直接暴露给前端。"""
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = reader.pages
        if len(pages) > MAX_PDF_PAGES:
            raise ValueError(f"PDF 页数过多（>{MAX_PDF_PAGES} 页），请拆分后导入")
        chunks = []
        text_pages = 0
        for page in pages:
            chunk = page.extract_text() or ""
            if chunk.strip():
                text_pages += 1
            chunks.append(chunk)
    except ValueError:
        raise
    except Exception as e:  # 加密、损坏、缺依赖等，统一成人话
        raise ValueError("PDF 无法打开（可能加密或损坏）") from e
    return "\n".join(chunks), len(pages), text_pages


def preview_text(filename: str, data: bytes) -> str:
    """取出可直接显示的纯文本；docx/xlsx 返回解析后的文本（格式不保留）。"""
    name = filename or ""
    suffix = ("." + name.rsplit(".", 1)[1].lower()) if "." in name else ""
    if suffix == ".docx":
        return _docx_text(data)
    if suffix == ".xlsx":
        return _xlsx_text(data)[0]
    return _decode_text(data)


def extract(filename: str, data: bytes) -> tuple[str, str, dict]:
    """返回 (文本, 抽取方式, meta)。抽取方式 ∈ {"text","docx","xlsx"}。"""
    name = filename or ""
    suffix = ("." + name.rsplit(".", 1)[1].lower()) if "." in name else ""

    if suffix not in SUPPORTED:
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
        return _truncate(text), "docx", {}

    if suffix == ".xlsx":
        text, sheets_total = _xlsx_text(data)
        text = _clean(text)
        if not text:
            raise ValueError("文件内容为空")
        text = _truncate(text)
        if sheets_total > 1:
            text += f"\n（只读取了第 1 张工作表，共 {sheets_total} 张；其余工作表未处理）"
        return text, "xlsx", {"sheets_total": sheets_total, "sheets_read": 1}

    if suffix == ".pdf":
        text, pages, text_pages = _pdf_text(data)
        if len(text.strip()) < MIN_PDF_TEXT:
            raise ValueError(
                "该 PDF 没有可提取的文本层（可能是扫描件）。"
                "请改用电子发票原件，或先用 OCR 转成文本再导入。"
            )
        return _truncate(_clean(text)), "pdf", {"pages": pages, "text_pages": text_pages}

    text = _clean(_decode_text(data))
    if not text:
        raise ValueError("文件内容为空")
    return text, "text", {}


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python ingest.py <文件路径>")
        raise SystemExit(2)
    path = sys.argv[1]
    with open(path, "rb") as f:
        raw = f.read()
    body, how, meta = extract(path, raw)
    print((len(body), how, meta, body[:200]))
