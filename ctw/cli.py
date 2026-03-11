"""
CLI 入口模块：处理命令行参数和程序流程。
"""

import argparse
import sys

from .analyzer import CodeAnalyzer
from .languages import LANG_PROFILES
from .printer import print_results

__version__ = "2.0.0"


def main():
    """主程序入口。"""
    parser = argparse.ArgumentParser(
        description="ctw - 代码行数统计工具，支持多种编程语言",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  ctw                          统计当前目录所有支持的语言
  ctw ./src -l python java     只统计 Python 和 Java
  ctw ./src --format json      以 JSON 格式输出
  ctw ./src --format csv       以 CSV 格式输出
  ctw ./src --group            按语言分组显示
  ctw ./src --sort-by code     按纯代码行数排序
  ctw ./src --top 10           只显示前 10 个文件
  ctw ./src --exclude test,docs  排除 test 和 docs 目录
  ctw ./src --include ".*_test"  只统计匹配的文件
  ctw ./src --git-only         只统计 git 跟踪的文件
  ctw ./src --diff main..dev   统计两个分支间的变更文件
  ctw ./src --cache            启用增量缓存
  ctw ./src --no-hash          不显示 SHA256 列
  ctw ./src --encoding gbk     指定文件编码
        """,
    )
    parser.add_argument(
        "path",
        nargs="?",
        default="./",
        help="要扫描的目录路径（默认当前目录）",
    )
    parser.add_argument(
        "-v", "--version",
        action="version",
        version=f"ctw {__version__}",
    )
    parser.add_argument(
        "-l", "--lang",
        nargs="+",
        default=None,
        help="指定语言（如 solidity python javascript），不指定则扫描全部支持的语言",
    )
    parser.add_argument(
        "--list-langs",
        action="store_true",
        help="列出所有支持的语言",
    )

    # 输出格式
    parser.add_argument(
        "-f", "--format",
        choices=["table", "json", "csv"],
        default="table",
        help="输出格式（默认 table）",
    )
    parser.add_argument(
        "--sort-by",
        choices=["total", "code", "dedup", "comments", "blanks", "complexity", "name", "lang"],
        default=None,
        help="按指定字段排序",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=None,
        help="只显示前 N 个文件",
    )
    parser.add_argument(
        "--group",
        action="store_true",
        help="按语言分组显示",
    )
    parser.add_argument(
        "--no-hash",
        action="store_true",
        help="不显示 SHA256 列",
    )

    # 过滤与排除
    parser.add_argument(
        "--exclude",
        type=str,
        default=None,
        help="排除的目录，逗号分隔（如 test,docs,vendor）",
    )
    parser.add_argument(
        "--include",
        type=str,
        default=None,
        help="只统计匹配正则表达式的文件名",
    )

    # Git 相关
    parser.add_argument(
        "--git-only",
        action="store_true",
        help="只统计 git 跟踪的文件",
    )
    parser.add_argument(
        "--diff",
        type=str,
        default=None,
        help="只统计两个 git ref 之间变更的文件（如 main..dev）",
    )

    # 性能与缓存
    parser.add_argument(
        "--cache",
        action="store_true",
        help="启用增量缓存（缓存到 .ctw_cache）",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=4,
        help="并行工作线程数（默认 4）",
    )

    # 编码
    parser.add_argument(
        "--encoding",
        type=str,
        default=None,
        help="指定文件编码（默认自动检测，回退 utf-8）",
    )

    # 输出控制
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="显示详细信息（进度、调试信息）",
    )
    parser.add_argument(
        "--quiet", "-q",
        action="store_true",
        help="安静模式，只输出数据",
    )

    args = parser.parse_args()

    # 列出支持的语言
    if args.list_langs:
        print("支持的语言:")
        for lang, profile in sorted(LANG_PROFILES.items()):
            exts = ", ".join(profile["extensions"])
            branch_kw = ", ".join(profile.get("branch_keywords", []))
            print(f"  {lang:12s}  扩展名: {exts}")
            if branch_kw:
                print(f"  {' ':12s}  分支关键字: {branch_kw}")
        return

    # 解析排除目录
    exclude_dirs = None
    if args.exclude:
        exclude_dirs = set(d.strip() for d in args.exclude.split(",") if d.strip())

    # 创建分析器
    analyzer = CodeAnalyzer(
        target_dir=args.path,
        languages=args.lang,
        exclude_dirs=exclude_dirs,
        include_pattern=args.include,
        git_only=args.git_only,
        encoding=args.encoding,
        use_cache=args.cache,
        max_workers=args.workers,
        verbose=args.verbose,
        quiet=args.quiet,
    )

    # 运行分析
    results = analyzer.run(diff_ref=args.diff)

    # 输出结果
    print_results(
        results,
        output_format=args.format,
        sort_by=args.sort_by,
        top=args.top,
        group_by_lang=args.group,
        show_hash=not args.no_hash,
        quiet=args.quiet,
    )
