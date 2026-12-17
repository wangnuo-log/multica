#!/usr/bin/env python3
"""Extract a bounded text or schema summary from a supplied attachment."""

import argparse
import csv
import io
import itertools
import json
import re
import sys
from pathlib import Path


PDF_LIMIT_MIB = 50
OTHER_FILE_LIMIT_MIB = 12
MAX_TEXT = 24000
MAX_PAGES = 25
MAX_COLUMNS = 60


def summarize(path):
    suffix = path.suffix.lower()
    limit_mib = PDF_LIMIT_MIB if suffix == ".pdf" else OTHER_FILE_LIMIT_MIB
    if not path.is_file() or path.stat().st_size > limit_mib * 1024 * 1024:
        raise ValueError("需要不超过 %d MiB 的本地附件文件" % limit_mib)
    result = {"file": path.name, "format": suffix.lstrip(".")}
    if suffix == ".pdf":
        import pypdfium2

        with pypdfium2.PdfDocument(path) as document:
            page_count = len(document)
            pages = []
            remaining = MAX_TEXT
            for index in range(min(page_count, MAX_PAGES)):
                page = document[index]
                text_page = page.get_textpage()
                text = text_page.get_text_range().strip()
                text_page.close()
                page.close()
                if text:
                    pages.append({"page": index + 1, "text": text[:remaining]})
                    remaining -= len(text)
                if remaining <= 0:
                    break
            result.update({"pages": pages, "page_count": page_count,
                           "truncated": page_count > MAX_PAGES or remaining <= 0})
            if not pages:
                result["review"] = "PDF 未提取到文本层，请提供摘要或可复制文字的 PDF。"
    elif suffix == ".xlsx":
        from openpyxl import load_workbook

        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            result["sheets"] = []
            for sheet in workbook.worksheets[:20]:
                header = next(sheet.iter_rows(min_row=1, max_row=1, max_col=MAX_COLUMNS,
                                              values_only=True), ())
                result["sheets"].append({"sheet": sheet.title, "columns": columns(header)})
            result["truncated"] = len(workbook.worksheets) > 20
        finally:
            workbook.close()
    else:
        if suffix not in (".txt", ".md", ".csv", ".tsv", ".json"):
            raise ValueError("支持有文本层 PDF、XLSX、CSV、TSV、JSON、TXT 和 Markdown")
        text = path.read_text(encoding="utf-8-sig")
        if suffix in (".csv", ".tsv"):
            reader = csv.reader(io.StringIO(text), delimiter="\t" if suffix == ".tsv" else ",")
            result["columns"] = columns(next(reader, ()))
        elif suffix == ".json":
            value = json.loads(text)
            result["root_type"] = type(value).__name__
            if isinstance(value, list):
                result["item_count"] = len(value)
                value = value[0] if value else None
            if isinstance(value, dict):
                result["keys"] = columns(value)
        else:
            result.update({"text": text[:MAX_TEXT], "truncated": len(text) > MAX_TEXT})
    return result


def columns(values):
    return [value.strip()[:120] for value in itertools.islice(values, MAX_COLUMNS)
            if isinstance(value, str) and value.strip()]


REDACT_NUMBER = re.compile(r"(?<!\d)(?:1[3-9]\d{9}|\d{17}[\dXx]|(?:62|4|5|9)\d{14,18})(?!\d)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        summary = summarize(args.file)
        output = json.dumps(summary, ensure_ascii=False)
        print(REDACT_NUMBER.sub("[号码已遮盖]", output))
    except (OSError, ValueError, ImportError, RuntimeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
