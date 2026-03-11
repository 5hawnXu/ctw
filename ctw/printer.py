"""
输出格式化模块：负责将分析结果以多种格式打印。
支持 table（rich/prettytable）、JSON、CSV 输出，按语言分组、排序、Top N。
"""

import csv
import io
import json
import sys
from collections import defaultdict
from dataclasses import asdict
from typing import List, Optional

from .analyzer import FileResult


TITLE = [
    "文件名", "语言", "代码行数", "注释", "空行",
    "版本/引入", "纯代码行数", "去重纯代码行数",
    "行内注释", "复杂度", "SHA256",
]

TITLE_SHORT = [
    "文件名", "语言", "代码行数", "注释", "空行",
    "版本/引入", "纯代码行数", "去重纯代码行数",
    "行内注释", "复杂度",
]

# 数值列索引（在 FileResult.to_list_v2 中的位置）
NUMERIC_COLS = list(range(2, 10))


def _sort_results(
    results: List[FileResult],
    sort_by: Optional[str] = None,
) -> List[FileResult]:
    """按指定字段排序结果。"""
    sort_map = {
        "total": lambda r: r.total,
        "code": lambda r: r.pure_code,
        "dedup": lambda r: r.dedup_code,
        "comments": lambda r: r.comments,
        "blanks": lambda r: r.blanks,
        "complexity": lambda r: r.complexity,
        "name": lambda r: r.filename,
        "lang": lambda r: r.language,
    }
    if sort_by and sort_by in sort_map:
        return sorted(results, key=sort_map[sort_by], reverse=(sort_by != "name" and sort_by != "lang"))
    return results


def _top_n(results: List[FileResult], top: Optional[int] = None) -> List[FileResult]:
    """只保留前 N 个结果。"""
    if top and top > 0:
        return results[:top]
    return results


def _result_to_row(r: FileResult, show_hash: bool = True) -> list:
    """将 FileResult 转为表格行。"""
    row = [
        r.filename, r.language, r.total, r.comments, r.blanks,
        r.imports, r.pure_code, r.dedup_code,
        r.inline_comments, r.complexity,
    ]
    if show_hash:
        row.append(r.sha256)
    return row


def print_results(
    file_results: List[FileResult],
    output_format: str = "table",
    sort_by: Optional[str] = None,
    top: Optional[int] = None,
    group_by_lang: bool = False,
    show_hash: bool = True,
    quiet: bool = False,
) -> None:
    """将文件分析结果以指定格式输出。"""
    if not file_results:
        if not quiet:
            print("未找到匹配的源代码文件。")
        return

    # 排序
    results = _sort_results(file_results, sort_by)
    # Top N
    results = _top_n(results, top)

    if output_format == "json":
        _print_json(results, group_by_lang)
    elif output_format == "csv":
        _print_csv(results, show_hash)
    else:
        _print_table(results, group_by_lang, show_hash, quiet)


def _print_json(results: List[FileResult], group_by_lang: bool = False) -> None:
    """JSON 格式输出。"""
    if group_by_lang:
        grouped = defaultdict(list)
        for r in results:
            grouped[r.language].append(asdict(r))

        # 添加语言汇总
        output = {}
        for lang, items in sorted(grouped.items()):
            summary = {
                "files": len(items),
                "total": sum(i["total"] for i in items),
                "comments": sum(i["comments"] for i in items),
                "blanks": sum(i["blanks"] for i in items),
                "imports": sum(i["imports"] for i in items),
                "pure_code": sum(i["pure_code"] for i in items),
                "dedup_code": sum(i["dedup_code"] for i in items),
                "inline_comments": sum(i["inline_comments"] for i in items),
                "complexity": sum(i["complexity"] for i in items),
            }
            output[lang] = {"summary": summary, "files": items}

        print(json.dumps(output, ensure_ascii=False, indent=2))
    else:
        data = {
            "files": [asdict(r) for r in results],
            "summary": {
                "file_count": len(results),
                "total": sum(r.total for r in results),
                "comments": sum(r.comments for r in results),
                "blanks": sum(r.blanks for r in results),
                "imports": sum(r.imports for r in results),
                "pure_code": sum(r.pure_code for r in results),
                "dedup_code": sum(r.dedup_code for r in results),
                "inline_comments": sum(r.inline_comments for r in results),
                "complexity": sum(r.complexity for r in results),
            },
        }
        print(json.dumps(data, ensure_ascii=False, indent=2))


def _print_csv(results: List[FileResult], show_hash: bool = True) -> None:
    """CSV 格式输出。"""
    output = io.StringIO()
    writer = csv.writer(output)
    header = TITLE if show_hash else TITLE_SHORT
    writer.writerow(header)
    for r in results:
        writer.writerow(_result_to_row(r, show_hash))
    print(output.getvalue(), end="")


def _print_table(
    results: List[FileResult],
    group_by_lang: bool = False,
    show_hash: bool = True,
    quiet: bool = False,
) -> None:
    """表格格式输出，优先使用 rich，回退到 prettytable。"""
    try:
        _print_rich_table(results, group_by_lang, show_hash, quiet)
    except (ImportError, UnicodeEncodeError):
        _print_prettytable(results, group_by_lang, show_hash, quiet)


def _print_rich_table(
    results: List[FileResult],
    group_by_lang: bool = False,
    show_hash: bool = True,
    quiet: bool = False,
) -> None:
    """使用 rich 库输出彩色表格。"""
    from rich.console import Console
    from rich.table import Table
    from rich.text import Text

    # 在 Windows 下强制 UTF-8 输出以避免 GBK 编码问题
    if sys.platform == "win32":
        import os as _os
        _os.system("")  # 启用 ANSI 转义序列
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except (AttributeError, OSError):
            pass
    console = Console()

    if group_by_lang:
        grouped = defaultdict(list)
        for r in results:
            grouped[r.language].append(r)

        grand_totals = [0] * 8
        grand_files = 0

        for lang, items in sorted(grouped.items()):
            table = Table(
                title=f"[{lang.upper()}] ({len(items)} 个文件)",
                show_lines=False,
                header_style="bold cyan",
            )
            _add_rich_columns(table, show_hash)

            totals = [0] * 8
            for r in items:
                row = _result_to_row(r, show_hash)
                _add_rich_row(table, row, show_hash)
                for i, col_idx in enumerate(NUMERIC_COLS):
                    totals[i] += row[col_idx]

            # 语言小计
            _add_rich_summary_row(table, f"小计 ({lang})", totals, show_hash)
            console.print(table)
            console.print()

            for i in range(8):
                grand_totals[i] += totals[i]
            grand_files += len(items)

        # 总计
        summary_table = Table(title="[总计]", header_style="bold green")
        summary_table.add_column("项目", style="bold")
        summary_table.add_column("数值", justify="right")
        labels = ["文件数", "代码行数", "注释", "空行", "版本/引入", "纯代码行数", "去重纯代码行数", "行内注释", "复杂度"]
        values = [grand_files] + grand_totals
        for label, val in zip(labels, values):
            summary_table.add_row(label, str(val))
        console.print(summary_table)
    else:
        table = Table(
            title=f"代码统计 ({len(results)} 个文件)",
            show_lines=False,
            header_style="bold cyan",
        )
        _add_rich_columns(table, show_hash)

        totals = [0] * 8
        for r in results:
            row = _result_to_row(r, show_hash)
            _add_rich_row(table, row, show_hash)
            for i, col_idx in enumerate(NUMERIC_COLS):
                totals[i] += row[col_idx]

        _add_rich_summary_row(table, "合计", totals, show_hash)
        console.print(table)

    if not quiet:
        console.print(f"\n共扫描 [bold green]{len(results)}[/bold green] 个文件")


def _add_rich_columns(table, show_hash: bool) -> None:
    """为 rich 表格添加列。"""
    table.add_column("文件名", style="white", no_wrap=True)
    table.add_column("语言", style="magenta")
    table.add_column("代码行数", justify="right", style="blue")
    table.add_column("注释", justify="right", style="green")
    table.add_column("空行", justify="right", style="dim")
    table.add_column("版本/引入", justify="right", style="yellow")
    table.add_column("纯代码行数", justify="right", style="cyan")
    table.add_column("去重纯代码行数", justify="right", style="bold cyan")
    table.add_column("行内注释", justify="right", style="green")
    table.add_column("复杂度", justify="right", style="red")
    if show_hash:
        table.add_column("SHA256", style="dim", no_wrap=True)


def _add_rich_row(table, row: list, show_hash: bool) -> None:
    """添加一行数据到 rich 表格。"""
    str_row = [str(x) for x in row]
    table.add_row(*str_row)


def _add_rich_summary_row(table, label: str, totals: list, show_hash: bool) -> None:
    """添加汇总行到 rich 表格。"""
    row = [f"[bold]{label}[/bold]", ""] + [f"[bold]{t}[/bold]" for t in totals]
    if show_hash:
        row.append("")
    table.add_row(*row)


def _print_prettytable(
    results: List[FileResult],
    group_by_lang: bool = False,
    show_hash: bool = True,
    quiet: bool = False,
) -> None:
    """使用 prettytable 输出（回退方案）。"""
    from prettytable import PrettyTable

    header = TITLE if show_hash else TITLE_SHORT

    if group_by_lang:
        grouped = defaultdict(list)
        for r in results:
            grouped[r.language].append(r)

        grand_totals = [0] * 8
        grand_files = 0

        for lang, items in sorted(grouped.items()):
            print(f"\n=== {lang.upper()} ({len(items)} 个文件) ===")
            table = PrettyTable()
            table.field_names = header
            table.align = "l"

            totals = [0] * 8
            for r in items:
                row = _result_to_row(r, show_hash)
                table.add_row(row)
                for i, col_idx in enumerate(NUMERIC_COLS):
                    totals[i] += row[col_idx]

            # 分隔行
            sep = _make_sep_row(show_hash)
            table.add_row(sep)
            summary_row = [f"小计 ({lang})", ""] + [str(t) for t in totals]
            if show_hash:
                summary_row.append("")
            table.add_row(summary_row)
            print(table)

            for i in range(8):
                grand_totals[i] += totals[i]
            grand_files += len(items)

        print(f"\n=== 总计 ===")
        print(f"文件数: {grand_files}")
        labels = ["代码行数", "注释", "空行", "版本/引入", "纯代码行数", "去重纯代码行数", "行内注释", "复杂度"]
        for label, val in zip(labels, grand_totals):
            print(f"  {label}: {val}")
    else:
        table = PrettyTable()
        table.field_names = header
        table.align = "l"

        totals = [0] * 8
        for r in results:
            row = _result_to_row(r, show_hash)
            table.add_row(row)
            for i, col_idx in enumerate(NUMERIC_COLS):
                totals[i] += row[col_idx]

        sep = _make_sep_row(show_hash)
        table.add_row(sep)
        summary_row = ["合计", ""] + [str(t) for t in totals]
        if show_hash:
            summary_row.append("")
        table.add_row(summary_row)
        print(table)

    if not quiet:
        print(f"\n共扫描 {len(results)} 个文件")


def _make_sep_row(show_hash: bool) -> list:
    """生成分隔行。"""
    sep = [
        "-" * 16, "------", "--------", "------", "------",
        "---------", "----------", "--------------",
        "--------", "------",
    ]
    if show_hash:
        sep.append("-" * 64)
    return sep
