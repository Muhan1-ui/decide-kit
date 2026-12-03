#!/usr/bin/env python3
"""Validate six-field GT headers in samples/sheet/*.md (pure stdlib).

For every sample table it parses the first-line GT comment and checks:

  1. GT 表格行 == number of non-empty markdown table body rows actually present
     (header rows and the `---` delimiter row are skipped; a body row that is
     entirely empty counts as a non-data spacer and is skipped too).
  2. Identity: 表格行 - 删除重复 - 删除汇总 == 清洗后行数.

Prints one line per file; exits non-zero (naming the offending files) if any
file fails either check. Intended to replace eyeballing the GT by hand.
"""
import glob
import os
import re
import sys

SHEET_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "..", "samples", "sheet")
GT_RE = re.compile(r"<!--\s*GT:(.*?)-->")
DELIM_CELL = re.compile(r"^:?-+:?$")
REQUIRED = ("表格行", "删除重复", "删除汇总", "清洗后行数", "修正", "类型")


def split_row(line):
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def parse_gt(line):
    m = GT_RE.search(line)
    if not m:
        return None
    fields = {}
    for part in m.group(1).split("|"):
        if "=" not in part:
            continue
        key, val = part.split("=", 1)
        fields[key.strip()] = val.strip()
    return fields


def count_body_rows(lines):
    """Count non-empty body rows across all markdown tables in the file."""
    total = 0
    i, n = 0, len(lines)
    while i < n:
        if lines[i].strip().startswith("|"):
            block = []
            j = i
            while j < n and lines[j].strip().startswith("|"):
                block.append(lines[j])
                j += 1
            # The delimiter row is the first row whose non-empty cells are all dashes.
            delim = None
            for k, ln in enumerate(block):
                cells = [c for c in split_row(ln) if c != ""]
                if cells and all(DELIM_CELL.match(c) for c in cells):
                    delim = k
                    break
            if delim is not None:
                for ln in block[delim + 1:]:
                    if any(c != "" for c in split_row(ln)):
                        total += 1
            i = j
        else:
            i += 1
    return total


def check_file(path):
    name = os.path.basename(path)
    with open(path, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    if not lines:
        return name, ["空文件"]
    gt = parse_gt(lines[0])
    if not gt:
        return name, ["首行缺少 GT 注释"]
    missing = [k for k in REQUIRED if k not in gt]
    if missing:
        return name, ["GT 缺字段: " + ",".join(missing)]
    try:
        declared = int(gt["表格行"])
        dup = int(gt["删除重复"])
        summary = int(gt["删除汇总"])
        cleaned = int(gt["清洗后行数"])
    except ValueError:
        return name, ["GT 数字字段不是整数"]

    actual = count_body_rows(lines)
    problems = []
    if declared != actual:
        problems.append("表格行 GT=%d 实际=%d" % (declared, actual))
    lhs = declared - dup - summary
    if lhs != cleaned:
        problems.append("恒等式 %d-%d-%d=%d != 清洗后=%d"
                        % (declared, dup, summary, lhs, cleaned))
    return name, problems


def main():
    files = sorted(glob.glob(os.path.join(SHEET_DIR, "*.md")))
    if not files:
        print("no samples found under %s" % SHEET_DIR)
        return 1
    failed = []
    for path in files:
        name, problems = check_file(path)
        if problems:
            failed.append(name)
            print("FAIL %s: %s" % (name, "; ".join(problems)))
        else:
            print("PASS %s" % name)
    print("\n%d/%d passed" % (len(files) - len(failed), len(files)))
    if failed:
        print("failed: " + ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
