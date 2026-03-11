"""
ctw - 代码行数统计工具，支持多种编程语言。
"""

from .cli import main, __version__
from .analyzer import CodeAnalyzer, FileResult
from .languages import LANG_PROFILES, EXT_TO_LANG
from .printer import print_results

__all__ = [
    "main",
    "__version__",
    "CodeAnalyzer",
    "FileResult",
    "LANG_PROFILES",
    "EXT_TO_LANG",
    "print_results",
]
