#!/usr/bin/env python3
"""生成演示用中文增值税电子普通发票 PDF（HTML 排版 → LibreOffice 无头转 PDF）。

    python scripts/make_demo_invoice_pdf.py

票面公司、税号、金额全部虚构，只用于演示。仅用标准库 + 已安装的 pypdf 做自检。
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "samples" / "invoice" / "test" / "demo-vat-invoice.pdf"
SOFFICE = Path(r"C:\Program Files\LibreOffice\program\soffice.exe")
TIMEOUT = 120

# LibreOffice 的 HTML 导入会忽略 td 上的 CSS border，表格网格改用 HTML 属性。
TBL = 'width="100%" border="1" cellspacing="0" cellpadding="4" bordercolor="#444444"'
OUTER = TBL.replace('cellpadding="4"', 'cellpadding="8"')

HTML = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>增值税电子普通发票</title>
<style>
@page {{ size: A4; margin: 12mm; }}
body {{ margin: 0; font-family: "Microsoft YaHei", "SimHei", sans-serif;
        color: #1a1a1a; font-size: 9.5pt; }}
</style>
</head>
<body>
<table {OUTER}>
  <tr>
    <td>

      <!-- 抬头 -->
      <table width="100%" border="0" cellspacing="0" cellpadding="0">
        <tr>
          <td width="18%"></td>
          <td align="center" style="font-size:21pt;font-weight:bold">增值税电子普通发票</td>
          <td width="18%" align="right">
            <span style="font-size:8pt;color:#555;border:0.5pt solid #888;padding:1mm 2mm">发票联</span>
          </td>
        </tr>
      </table>
      <hr size="2" color="#444444">

      <!-- 票号信息 -->
      <table width="100%" border="0" cellspacing="0" cellpadding="3" style="font-size:9pt">
        <tr>
          <td width="30%">发票代码：042002101602</td>
          <td width="30%">发票号码：15230894</td>
          <td width="40%" align="right">开票日期：2026年05月06日</td>
        </tr>
        <tr>
          <td colspan="3">校验码：83719 44012 88305 27160</td>
        </tr>
      </table>

      <!-- 购买方 -->
      <table {TBL} style="font-size:9pt">
        <tr>
          <td width="14%" align="center" valign="middle" bgcolor="#f2f2f2"><b>购买方</b></td>
          <td>
            名称：恒星物流有限公司<br>
            统一社会信用代码/纳税人识别号：91330100MA2XXXX1XK<br>
            地址、电话：杭州市滨江区江晖路 588 号 0571-8888xxxx<br>
            开户行及账号：中国银行杭州滨江支行 3751 0000 0000 0001
          </td>
        </tr>
      </table>

      <!-- 明细 -->
      <table {TBL} style="font-size:8.5pt">
        <tr align="center" bgcolor="#f2f2f2">
          <th width="28%">货物或应税劳务、服务名称</th>
          <th width="12%">规格型号</th>
          <th width="7%">单位</th>
          <th width="9%">数量</th>
          <th width="12%">单价</th>
          <th width="12%">金额</th>
          <th width="8%">税率</th>
          <th width="12%">税额</th>
        </tr>
        <tr align="center">
          <td align="left">*办公家具*人体工学办公椅</td>
          <td>HB-200</td>
          <td>把</td>
          <td align="right">20</td>
          <td align="right">300.00</td>
          <td align="right">6000.00</td>
          <td align="right">13%</td>
          <td align="right">780.00</td>
        </tr>
        <tr>
          <td colspan="5" align="center"><b>合计</b></td>
          <td align="right"><b>¥6000.00</b></td>
          <td></td>
          <td align="right"><b>¥780.00</b></td>
        </tr>
        <tr>
          <td colspan="8" style="font-size:10.5pt;font-weight:bold;padding:6pt 4pt">
            价税合计（大写）陆仟柒佰捌拾元整　　（小写）¥6780.00
          </td>
        </tr>
      </table>

      <!-- 销售方 -->
      <table {TBL} style="font-size:9pt">
        <tr>
          <td width="14%" align="center" valign="middle" bgcolor="#f2f2f2"><b>销售方</b></td>
          <td>
            名称：云启科技有限公司<br>
            统一社会信用代码/纳税人识别号：91330100MA2ABCD2XX<br>
            地址、电话：杭州市余杭区文一西路 969 号 0571-8666xxxx<br>
            开户行及账号：招商银行杭州余杭支行 5719 0000 0000 0002
          </td>
        </tr>
      </table>

      <!-- 备注 -->
      <table {TBL} style="font-size:9pt">
        <tr>
          <td>备注：订单号 SO-2026-0506-001</td>
        </tr>
      </table>

      <!-- 底部 -->
      <div style="font-size:9pt;padding-top:10pt">收款人：王静　　复核：李强　　开票人：张伟　　销售方（章）</div>

    </td>
  </tr>
</table>
</body>
</html>
"""


def convert(html_path, outdir, profile):
    cmd = [
        str(SOFFICE),
        f"-env:UserInstallation={profile.as_uri()}",
        "--headless",
        "--norestore",
        "--convert-to",
        "pdf",
        "--outdir",
        str(outdir),
        str(html_path),
    ]
    return subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=TIMEOUT,
    )


def fail(msg):
    print(msg)
    return 1


def main():
    if not SOFFICE.exists():
        return fail("未找到 LibreOffice，无法生成演示发票；请安装或手工提供样例")

    with tempfile.TemporaryDirectory(prefix="demo_invoice_") as td:
        tmp = Path(td)
        html_path = tmp / "demo-vat-invoice_tmp.html"
        html_path.write_text(HTML, encoding="utf-8")
        try:
            proc = convert(html_path, tmp, tmp / "lo-profile")
        except (OSError, subprocess.TimeoutExpired) as exc:
            return fail(f"LibreOffice 转换失败：{' '.join(str(exc).split())[:160]}")

        pdf = tmp / "demo-vat-invoice_tmp.pdf"
        if proc.returncode != 0 or not pdf.exists():
            lines = (proc.stderr or proc.stdout or "").strip().splitlines()
            return fail("LibreOffice 转换失败" + (f"：{lines[-1][:160]}" if lines else ""))
        OUT.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(pdf, OUT)

    try:
        import pypdf

        reader = pypdf.PdfReader(str(OUT))
        text = (reader.pages[0].extract_text() if reader.pages else "") or ""
        problems = []
        if len(reader.pages) != 1:
            problems.append(f"页数为 {len(reader.pages)}，应为 1")
        for needle in ("增值税电子普通发票", "发票代码", "价税合计", "人体工学办公椅"):
            if needle not in text:
                problems.append(f"缺少「{needle}」")
        if "VAT E-INVOICE" in text:
            problems.append("仍含旧英文占位")
        if problems:
            print("自检失败：" + "；".join(problems))
            print("实际抽出前 200 字：" + " ".join(text.split())[:200])
            return 1
    except Exception as exc:  # pypdf 缺失、文件损坏等
        return fail(f"自检失败：{type(exc).__name__}: {exc}")

    print(f"已生成 {OUT}（{OUT.stat().st_size} 字节）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
