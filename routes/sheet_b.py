"""D5c 路线 B：出规则 + 固定 Python 代码执行（只调用模型一次产出规则）。

流程：
1. 把表格交给模型，得到机器可执行的清洗规则 JSON（非法 JSON 重试一次）；
2. 用本文件里的 execute_rules() 以确定性 Python 代码执行规则，
   产出与路线 A 相同的 {"rows", "changes", "rules"}。

执行顺序固定：删空行 → 删汇总行 → 按 column_rules 逐列清洗 → 删完全重复行。
同一份输入 + 同一份规则 => 完全相同的输出。规则不合法（列不存在、op 未知等）
时返回 {"error": "..."}，不猜。

单独验证执行器（不调模型）：
    python routes/sheet_b.py --exec rules.json samples/sheet/clean-03.md
"""
import datetime as dt
import json
import os
import re
import sys
import unicodedata
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sheet_a import chat, _read_input, resolve_prompt  # noqa: E402

ALLOWED_OPS = ("strip_currency", "to_date", "to_unit", "to_number", "trim", "fix_typo")
SUMMARY_PREFIXES = ("合计", "小计", "总计", "汇总")
EMPTY_TOKENS = {"", "-", "—", "–", "/", "N/A", "n/a", "NA", "无数据"}
DELIM_CELL_RE = re.compile(r"^:?-+:?$")
CN_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
             "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
CN_UNITS = {"十": 10, "百": 100, "千": 1000}
CN_BIG = {"万": 10000, "亿": 100000000}


class ExecError(Exception):
    pass


# ---------------- 表格解析 ----------------

def split_row(line: str):
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _is_delim(line: str) -> bool:
    if not line.lstrip().startswith("|"):
        return False
    cells = [c for c in split_row(line) if c != ""]
    return bool(cells) and all(DELIM_CELL_RE.match(c) for c in cells)


def parse_markdown_table(md: str):
    """返回 (header, data_rows)。表头取 --- 分隔行紧邻的上一行（忽略更上面的合并表头）；
    数据行只取分隔行之后连续的 | 开头行，表尾备注等非表格行自动丢弃。"""
    lines = md.splitlines()
    delim = next((i for i, ln in enumerate(lines) if _is_delim(ln)), None)
    if delim is None:
        raise ExecError("未找到 markdown 表格（缺少 --- 分隔行）")
    h = delim - 1
    while h >= 0 and not lines[h].strip():
        h -= 1
    if h < 0 or not lines[h].lstrip().startswith("|"):
        raise ExecError("未找到表头（--- 分隔行上一行不是表格行）")
    header = split_row(lines[h])
    if not any(header):
        raise ExecError("表头为空")
    rows = []
    for ln in lines[delim + 1:]:
        if not ln.lstrip().startswith("|"):
            break
        rows.append(split_row(ln))
    for i, r in enumerate(rows, 1):
        if len(r) != len(header):
            raise ExecError("第 %d 个数据行有 %d 列，表头有 %d 列" % (i, len(r), len(header)))
    return header, rows


# ---------------- 数值 / 单位 / 日期 ----------------

def _nfkc(s: str) -> str:
    return unicodedata.normalize("NFKC", s)


def _cn2num(s: str) -> int:
    total = section = number = 0
    for ch in s:
        if ch in CN_DIGITS:
            number = CN_DIGITS[ch]
        elif ch in CN_UNITS:
            unit = CN_UNITS[ch]
            if number == 0:
                number = 1
            section += number * unit
            number = 0
        elif ch in CN_BIG:
            section = (section + number) * CN_BIG[ch]
            total += section
            section = number = 0
        else:
            raise ValueError("不是中文数字：%r" % ch)
    return total + section + number


def _parse_number(s: str):
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if re.fullmatch(r"-?\d*\.\d+", s):
        return float(s)
    if re.fullmatch(r"[负零〇一二两三四五六七八九十百千万亿]+", s):
        neg = s.startswith("负")
        body = s[1:] if neg else s
        if not body:
            raise ValueError("空数字")
        val = _cn2num(body)
        return -val if neg else val
    raise ValueError("无法解析为数值：%r" % s)


def op_to_number(value):
    s = _nfkc(str(value)).strip()
    if s in EMPTY_TOKENS:
        return value
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg = True
        s = s[1:-1].strip()
    s = s.replace("¥", "").replace("￥", "").replace("$", "")
    s = s.replace(",", "").replace(" ", "").replace("　", "").replace("元", "")
    if s in EMPTY_TOKENS:
        return value
    try:
        num = _parse_number(s)
    except ValueError:
        return value
    return -num if neg else num


def op_strip_currency(value, to_number: bool):
    s = _nfkc(str(value))
    for ch in ("¥", "￥", "$", ",", " "):
        s = s.replace(ch, "")
    s = s.strip()
    if to_number:
        return op_to_number(s)
    return s


def _fmt_decimal(d: Decimal) -> str:
    s = format(d.normalize(), "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


UNIT_ALIAS = {"kg": "kg", "g": "g", "克": "g", "千克": "kg", "公斤": "kg"}


def op_to_unit(value, unit: str):
    s = _nfkc(str(value)).strip()
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*(kg|g|克|千克|公斤)", s, re.IGNORECASE)
    if not m:
        return value
    num = Decimal(m.group(1))
    src = UNIT_ALIAS[m.group(2).lower()]
    if src == unit:
        return _fmt_decimal(num) + unit
    if src == "kg" and unit == "g":
        num *= 1000
    elif src == "g" and unit == "kg":
        num /= 1000
    return _fmt_decimal(num) + unit


def _classify_date(value):
    """返回 ('full', y, m, d) / ('md', None, m, d) / ('invalid', y, m, d) / ('none',)。"""
    s = _nfkc(str(value)).strip()
    s = s.replace("年", "-").replace("月", "-").replace("日", "")
    s = s.replace("/", "-").replace(".", "-").strip("-")
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if not m:
        m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            dt.date(y, mo, d)
        except ValueError:
            return ("invalid", y, mo, d)
        return ("full", y, mo, d)
    m = re.fullmatch(r"(\d{1,2})-(\d{1,2})", s)
    if m:
        mo, d = int(m.group(1)), int(m.group(2))
        try:
            dt.date(2000, mo, d)  # 只校验月日范围
        except ValueError:
            return ("invalid", None, mo, d)
        return ("md", None, mo, d)
    return ("none",)


def _infer_year(values):
    years = []
    for v in values:
        c = _classify_date(v)
        if c[0] == "full":
            years.append(c[1])
    if not years:
        return None
    counts = {}
    first = {}
    for i, y in enumerate(years):
        counts[y] = counts.get(y, 0) + 1
        first.setdefault(y, i)
    return max(counts, key=lambda y: (counts[y], -first[y]))


def op_to_date_batch(values):
    ref_year = _infer_year(values)
    out = []
    for v in values:
        kind = _classify_date(v)
        if kind[0] == "full":
            out.append("%04d-%02d-%02d" % (kind[1], kind[2], kind[3]))
        elif kind[0] == "md" and ref_year is not None:
            out.append("%04d-%02d-%02d" % (ref_year, kind[2], kind[3]))
        elif kind[0] == "invalid":
            out.append("")  # 不存在/越界的日期置空，不臆造
        else:
            out.append(v)
    return out


def op_trim(value):
    s = str(value).replace("　", "")
    s = re.sub(r"[ \t\r\n]+", " ", s)
    return s.strip()


def _typo_mapping(rule):
    mapping = rule.get("map")
    if mapping is None:
        mapping = rule.get("mapping")
    if mapping is None and isinstance(rule.get("from"), str) and isinstance(rule.get("to"), str):
        mapping = {rule["from"]: rule["to"]}
    if not isinstance(mapping, dict) or not mapping:
        raise ExecError("fix_typo 必须带 map 映射，例如 {\"上晦仓\":\"上海仓\"}")
    return {str(k): str(v) for k, v in mapping.items()}


def _apply_typo(value, mapping, keys):
    s = str(value)
    if s in mapping:
        return mapping[s]
    for k in keys:
        s = s.replace(k, mapping[k])
    return s


# ---------------- 执行器 ----------------

def _as_bool(rules, key):
    v = rules.get(key, False)
    if not isinstance(v, bool):
        raise ExecError("%s 必须是布尔值，实际为 %r" % (key, v))
    return v


def _row_text(cells):
    return " | ".join(str(c) for c in cells)


def _is_summary_row(cells):
    for c in cells:
        c = c.strip()
        if c:
            return c.startswith(SUMMARY_PREFIXES)
    return False


def _describe_rule(rule):
    op = rule["op"]
    if op == "strip_currency":
        return "strip_currency%s" % ("+to_number" if rule.get("to_number") else "")
    if op == "to_date":
        return "to_date→%s" % rule.get("format", "YYYY-MM-DD")
    if op == "to_unit":
        return "to_unit→%s" % rule.get("unit")
    if op == "fix_typo":
        pairs = ",".join("%s→%s" % (k, v) for k, v in sorted(_typo_mapping(rule).items()))
        return "fix_typo[%s]" % pairs
    return op


def _execute(table_md: str, rules: dict) -> dict:
    if not isinstance(rules, dict):
        raise ExecError("规则顶层不是 JSON 对象")
    drop_dup = _as_bool(rules, "drop_duplicates")
    drop_sum = _as_bool(rules, "drop_summary_rows")
    drop_empty = _as_bool(rules, "drop_empty_rows")

    header, data = parse_markdown_table(table_md)

    columns = rules.get("columns")
    if columns is not None:
        if not isinstance(columns, list) or not all(isinstance(c, str) and c.strip() for c in columns):
            raise ExecError("columns 必须是非空字符串数组")
        columns = [c.strip() for c in columns]
        if len(columns) != len(header):
            raise ExecError("columns 有 %d 列，表头有 %d 列，无法对应" % (len(columns), len(header)))
        header = columns
    if len(set(header)) != len(header):
        raise ExecError("列名有重复：%s" % ",".join(header))

    column_rules = rules.get("column_rules", [])
    if column_rules is None:
        column_rules = []
    if not isinstance(column_rules, list):
        raise ExecError("column_rules 必须是数组")
    checked = []
    for i, rule in enumerate(column_rules, 1):
        if not isinstance(rule, dict):
            raise ExecError("column_rules 第 %d 条不是对象" % i)
        col, op = rule.get("column"), rule.get("op")
        if not isinstance(col, str) or col not in header:
            raise ExecError("column_rules 第 %d 条指向不存在的列：%r" % (i, col))
        if op not in ALLOWED_OPS:
            raise ExecError("column_rules 第 %d 条 op 不允许：%r（只允许 %s）"
                            % (i, op, " / ".join(ALLOWED_OPS)))
        if op == "to_date":
            fmt = str(rule.get("format", "YYYY-MM-DD")).upper()
            if fmt != "YYYY-MM-DD":
                raise ExecError("to_date 只支持 format=YYYY-MM-DD，实际为 %r" % rule.get("format"))
        if op == "to_unit":
            unit = str(rule.get("unit", "")).lower()
            if unit not in ("kg", "g"):
                raise ExecError("to_unit 的 unit 只能是 kg 或 g，实际为 %r" % rule.get("unit"))
        if op == "fix_typo":
            _typo_mapping(rule)
        checked.append(rule)

    changes = []
    kept = []
    for idx, cells in enumerate(data, 1):
        cells = [c.strip() for c in cells]
        if drop_empty and all(c in EMPTY_TOKENS for c in cells):
            changes.append({"row": idx, "column": "(整行)", "from": _row_text(cells),
                            "to": "", "reason": "删除空占位行"})
            continue
        if drop_sum and _is_summary_row(cells):
            changes.append({"row": idx, "column": "(整行)", "from": _row_text(cells),
                            "to": "", "reason": "删除汇总行"})
            continue
        kept.append({"idx": idx, "cells": cells})

    for rule in checked:
        col, op = rule["column"], rule["op"]
        ci = header.index(col)
        values = [rec["cells"][ci] for rec in kept]
        if op == "to_date":
            new_values = op_to_date_batch(values)
        elif op == "fix_typo":
            mapping = _typo_mapping(rule)
            keys = sorted(mapping, key=len, reverse=True)
            new_values = [_apply_typo(v, mapping, keys) for v in values]
        elif op == "trim":
            new_values = [op_trim(v) for v in values]
        elif op == "to_number":
            new_values = [op_to_number(v) for v in values]
        elif op == "strip_currency":
            tn = rule.get("to_number", False)
            if not isinstance(tn, bool):
                raise ExecError("strip_currency 的 to_number 必须是布尔值")
            new_values = [op_strip_currency(v, tn) for v in values]
        else:  # to_unit
            new_values = [op_to_unit(v, str(rule.get("unit")).lower()) for v in values]
        for rec, old, new in zip(kept, values, new_values):
            rec["cells"][ci] = new
            # 文本没有实际变化（如 "1200" -> 1200）不算一处修改
            if str(new) != str(old):
                changes.append({"row": rec["idx"], "column": col, "from": old,
                                "to": new, "reason": _describe_rule(rule)})

    if drop_dup:
        seen = set()
        deduped = []
        for rec in kept:
            key = tuple(rec["cells"])
            if key in seen:
                changes.append({"row": rec["idx"], "column": "(整行)",
                                "from": _row_text(rec["cells"]), "to": "",
                                "reason": "删除重复行"})
            else:
                seen.add(key)
                deduped.append(rec)
        kept = deduped

    applied = []
    if drop_empty:
        applied.append("drop_empty_rows")
    if drop_sum:
        applied.append("drop_summary_rows")
    for rule in checked:
        applied.append("%s: %s" % (rule["column"], _describe_rule(rule)))
    if drop_dup:
        applied.append("drop_duplicates")

    rows = [dict(zip(header, rec["cells"])) for rec in kept]
    return {"rows": rows, "changes": changes, "rules": applied}


def execute_rules(table_md: str, rules: dict) -> dict:
    """确定性执行规则；失败返回 {"error": "..."}。"""
    try:
        return _execute(table_md, rules)
    except ExecError as e:
        return {"error": str(e)}
    except Exception as e:  # noqa: BLE001  规则形状异常也不能让 provider 崩掉
        return {"error": "%s: %s" % (type(e).__name__, e)}


# ---------------- 模型调用 ----------------

def parse_rules_text(raw: str):
    s = raw.strip()
    if s.startswith("```"):
        s = s.split("\n", 1)[1] if "\n" in s else ""
        if s.rstrip().endswith("```"):
            s = s.rstrip()[:-3]
    s = s.strip()
    try:
        obj = json.loads(s)
    except Exception:  # noqa: BLE001
        i, j = s.find("{"), s.rfind("}")
        if i < 0 or j <= i:
            raise
        obj = json.loads(s[i:j + 1])
    if not isinstance(obj, dict):
        raise ValueError("规则顶层不是 JSON 对象")
    return obj


def rules_from_model(prompt: str):
    last = ""
    for _ in range(2):
        raw = chat(prompt)
        last = raw
        try:
            return parse_rules_text(raw), None
        except Exception:  # noqa: BLE001
            continue
    return None, "RULES_INVALID_JSON: " + last[:800]


def run(prompt: str, vars_) -> str:
    full_prompt = resolve_prompt(prompt, vars_)
    rules, err = rules_from_model(full_prompt)
    if err is not None:
        return json.dumps({"error": err}, ensure_ascii=False)
    return json.dumps(execute_rules(full_prompt, rules), ensure_ascii=False)


def call_api(prompt, options=None, context=None):
    vars_ = (context or {}).get("vars", {}) or {}
    try:
        return {"output": run(prompt, vars_)}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) >= 4 and sys.argv[1] == "--exec":
        with open(sys.argv[2], encoding="utf-8") as f:
            rules_obj = json.load(f)
        with open(sys.argv[3], encoding="utf-8") as f:
            table_text = f.read()
        sys.stdout.write(json.dumps(execute_rules(table_text, rules_obj),
                                    ensure_ascii=False, indent=1))
        sys.exit(0)
    p, v = _read_input()
    try:
        sys.stdout.write(run(p, v))
    except Exception as e:  # noqa: BLE001
        sys.stdout.write("PROVIDER_ERROR: " + str(e))
