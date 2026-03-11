"""
核心分析模块：负责文件扫描和代码行数统计。
支持并行扫描、增量缓存、圈复杂度、行内注释检测、编码检测、Git 感知等。
"""

import hashlib
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from .languages import LANG_PROFILES, EXT_TO_LANG


@dataclass
class FileResult:
    """单个文件的统计结果。"""
    filename: str = ""
    filepath: str = ""
    language: str = ""
    total: int = 0
    comments: int = 0
    blanks: int = 0
    imports: int = 0
    pure_code: int = 0
    dedup_code: int = 0
    inline_comments: int = 0
    complexity: int = 0
    sha256: str = ""

    def to_list(self) -> list:
        """兼容旧版输出格式。"""
        return [
            self.filename, self.total, self.comments, self.blanks,
            self.imports, self.pure_code, self.dedup_code,
            self.inline_comments, self.complexity, self.sha256,
        ]


CACHE_FILE = ".ctw_cache"


class CodeAnalyzer:
    """代码行数统计分析器，支持多语言。"""

    # 默认排除的目录
    DEFAULT_EXCLUDE_DIRS: Set[str] = {
        ".git", ".svn", ".hg",
        "node_modules", "__pycache__", ".tox", ".mypy_cache",
        "build", "dist", ".eggs", "*.egg-info",
        "venv", ".venv", "env",
        "target",  # Rust/Java
    }

    def __init__(
        self,
        target_dir: str = "./",
        languages: Optional[List[str]] = None,
        exclude_dirs: Optional[Set[str]] = None,
        include_pattern: Optional[str] = None,
        git_only: bool = False,
        encoding: Optional[str] = None,
        use_cache: bool = False,
        max_workers: int = 4,
        verbose: bool = False,
        quiet: bool = False,
    ):
        self.target_dir = target_dir
        self.languages = languages
        self.file_results: List[FileResult] = []
        self._code_hashes: Set[str] = set()
        self._file_hashes: Set[str] = set()
        self._target_exts = self._build_ext_filter()
        self._include_pattern = re.compile(include_pattern) if include_pattern else None
        self._git_only = git_only
        self._encoding = encoding
        self._use_cache = use_cache
        self._max_workers = max_workers
        self._verbose = verbose
        self._quiet = quiet
        self._cache: Dict[str, dict] = {}
        self._git_files: Optional[Set[str]] = None

        # 合并排除目录
        self._exclude_dirs = set(self.DEFAULT_EXCLUDE_DIRS)
        if exclude_dirs:
            self._exclude_dirs.update(exclude_dirs)

        # 加载 .ctwignore
        self._load_ctwignore()

        # 加载缓存
        if self._use_cache:
            self._load_cache()

        # Git 文件列表
        if self._git_only:
            self._git_files = self._get_git_files()

    def _build_ext_filter(self) -> Set[str]:
        """根据用户选择的语言构建要扫描的扩展名集合。"""
        if self.languages:
            exts: Set[str] = set()
            for lang in self.languages:
                lang = lang.lower()
                if lang in LANG_PROFILES:
                    exts.update(LANG_PROFILES[lang]["extensions"])
                else:
                    print(f"[警告] 不支持的语言: {lang}，已跳过")
            return exts
        return set(EXT_TO_LANG.keys())

    def _load_ctwignore(self) -> None:
        """加载 .ctwignore 文件中的排除规则。"""
        ignore_path = os.path.join(self.target_dir, ".ctwignore")
        if os.path.isfile(ignore_path):
            try:
                with open(ignore_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith("#"):
                            self._exclude_dirs.add(line)
                if self._verbose:
                    print(f"[信息] 已加载 .ctwignore 规则")
            except Exception as e:
                if not self._quiet:
                    print(f"[警告] 读取 .ctwignore 失败: {e}")

    def _load_cache(self) -> None:
        """加载增量缓存。"""
        cache_path = os.path.join(self.target_dir, CACHE_FILE)
        if os.path.isfile(cache_path):
            try:
                with open(cache_path, "r", encoding="utf-8") as f:
                    self._cache = json.load(f)
                if self._verbose:
                    print(f"[信息] 已加载缓存，包含 {len(self._cache)} 条记录")
            except Exception:
                self._cache = {}

    def _save_cache(self) -> None:
        """保存增量缓存。"""
        cache_path = os.path.join(self.target_dir, CACHE_FILE)
        cache_data: Dict[str, dict] = {}
        for result in self.file_results:
            mtime = os.path.getmtime(result.filepath) if os.path.exists(result.filepath) else 0
            cache_data[result.filepath] = {
                "mtime": mtime,
                "sha256": result.sha256,
                "data": asdict(result),
            }
        try:
            with open(cache_path, "w", encoding="utf-8") as f:
                json.dump(cache_data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            if not self._quiet:
                print(f"[警告] 保存缓存失败: {e}")

    def _get_git_files(self) -> Optional[Set[str]]:
        """获取 git 跟踪的文件列表。"""
        try:
            result = subprocess.run(
                ["git", "ls-files"],
                cwd=self.target_dir,
                capture_output=True,
                text=True,
                timeout=30,
            )
            if result.returncode == 0:
                files = set()
                for line in result.stdout.strip().split("\n"):
                    if line:
                        files.add(os.path.normpath(os.path.join(self.target_dir, line)))
                if self._verbose:
                    print(f"[信息] Git 模式：共 {len(files)} 个跟踪文件")
                return files
            else:
                if not self._quiet:
                    print("[警告] git ls-files 失败，回退到普通扫描模式")
                return None
        except (FileNotFoundError, subprocess.TimeoutExpired):
            if not self._quiet:
                print("[警告] 未找到 git 或超时，回退到普通扫描模式")
            return None

    def get_git_diff_files(self, diff_ref: str) -> Optional[Set[str]]:
        """获取两个 git ref 之间变更的文件列表。"""
        try:
            # 支持 branch1..branch2 格式
            if ".." in diff_ref:
                parts = diff_ref.split("..")
                cmd = ["git", "diff", "--name-only", parts[0], parts[1]]
            else:
                cmd = ["git", "diff", "--name-only", diff_ref]

            result = subprocess.run(
                cmd,
                cwd=self.target_dir,
                capture_output=True,
                text=True,
                timeout=30,
            )
            if result.returncode == 0:
                files = set()
                for line in result.stdout.strip().split("\n"):
                    if line:
                        full_path = os.path.normpath(os.path.join(self.target_dir, line))
                        if os.path.isfile(full_path):
                            files.add(full_path)
                return files
            return None
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return None

    def _should_exclude(self, dirname: str) -> bool:
        """判断目录是否应被排除。"""
        for pattern in self._exclude_dirs:
            if pattern.startswith("*"):
                if dirname.endswith(pattern[1:]):
                    return True
            elif dirname == pattern:
                return True
        return False

    def _detect_encoding(self, filepath: str) -> str:
        """检测文件编码。"""
        if self._encoding:
            return self._encoding
        try:
            import chardet
            with open(filepath, "rb") as f:
                raw = f.read(8192)
            detected = chardet.detect(raw)
            if detected and detected.get("encoding"):
                return detected["encoding"]
        except ImportError:
            pass
        except Exception:
            pass
        return "utf-8"

    def run(self, diff_ref: Optional[str] = None) -> List[FileResult]:
        """扫描目录并统计所有匹配文件，返回结果列表。"""
        self.file_results = []
        diff_files: Optional[Set[str]] = None

        if diff_ref:
            diff_files = self.get_git_diff_files(diff_ref)
            if diff_files is None:
                if not self._quiet:
                    print(f"[错误] 无法获取 diff 文件列表: {diff_ref}")
                return []
            if self._verbose:
                print(f"[信息] Diff 模式：{len(diff_files)} 个变更文件")

        # 收集待分析文件
        file_tasks: List[Tuple[str, str, str]] = []  # (filepath, filename, lang)

        for root, dirs, files in os.walk(self.target_dir):
            dirs[:] = [d for d in dirs if not self._should_exclude(d)]
            for filename in sorted(files):
                ext = os.path.splitext(filename)[1].lower()
                if ext not in self._target_exts:
                    continue
                lang = EXT_TO_LANG.get(ext)
                if lang is None:
                    continue

                filepath = os.path.join(root, filename)
                filepath_norm = os.path.normpath(filepath)

                # --include 过滤
                if self._include_pattern and not self._include_pattern.search(filename):
                    continue

                # --git-only 过滤
                if self._git_files is not None and filepath_norm not in self._git_files:
                    continue

                # --diff 过滤
                if diff_files is not None and filepath_norm not in diff_files:
                    continue

                file_tasks.append((filepath, filename, lang))

        # 并行分析文件
        results: List[FileResult] = []
        total_files = len(file_tasks)

        if self._max_workers > 1 and total_files > 1:
            with ThreadPoolExecutor(max_workers=self._max_workers) as executor:
                futures = {}
                for filepath, filename, lang in file_tasks:
                    future = executor.submit(self._process_file, filepath, filename, lang)
                    futures[future] = filepath

                for i, future in enumerate(as_completed(futures), 1):
                    result = future.result()
                    if result is not None:
                        results.append(result)
                    if self._verbose and total_files > 10 and i % 50 == 0:
                        print(f"[进度] {i}/{total_files} 文件已处理")
        else:
            for i, (filepath, filename, lang) in enumerate(file_tasks, 1):
                result = self._process_file(filepath, filename, lang)
                if result is not None:
                    results.append(result)
                if self._verbose and total_files > 10 and i % 50 == 0:
                    print(f"[进度] {i}/{total_files} 文件已处理")

        # 按文件名排序保持稳定输出
        results.sort(key=lambda r: r.filepath)
        self.file_results = results

        # 保存缓存
        if self._use_cache:
            self._save_cache()

        return self.file_results

    def _process_file(self, filepath: str, filename: str, lang: str) -> Optional[FileResult]:
        """处理单个文件：去重检查 + 缓存检查 + 分析。"""
        try:
            # 文件级去重
            file_hash = self._sha256(filepath)
            if file_hash in self._file_hashes:
                return None
            self._file_hashes.add(file_hash)

            # 增量缓存检查
            if self._use_cache and filepath in self._cache:
                cached = self._cache[filepath]
                mtime = os.path.getmtime(filepath)
                if cached.get("mtime") == mtime and cached.get("sha256") == file_hash:
                    data = cached["data"]
                    return FileResult(**data)

            return self._analyze_file(filepath, filename, lang, file_hash)
        except Exception as e:
            if not self._quiet:
                print(f"[错误] 处理 {filepath} 失败: {e}")
            return None

    def _analyze_file(self, filepath: str, filename: str, lang: str, file_hash: str) -> FileResult:
        """分析单个文件，返回 FileResult。"""
        profile = LANG_PROFILES[lang]
        single_comments = profile["single_line_comments"]
        ml_start = profile["multi_line_comment_start"]
        ml_end = profile["multi_line_comment_end"]
        # Python 的 ''' 备选多行注释
        ml_alt_start = profile.get("multi_line_comment_alt_start")
        ml_alt_end = profile.get("multi_line_comment_alt_end")
        import_kw = profile["import_keywords"]
        block_kw = profile["block_keywords"]
        skip_types = profile["skip_block_types"]
        block_end = profile["block_end"]
        branch_kw = profile.get("branch_keywords", [])

        in_multiline_comment = False
        current_ml_end = ml_end  # 当前多行注释的结束标记
        comments = 0
        blanks = 0
        imports = 0
        inline_comments = 0
        complexity = 0
        repeat = 0

        # block 去重状态
        in_block = False
        block_depth = 0
        block_code = ""
        block_lines = 0
        block_type = ""

        encoding = self._detect_encoding(filepath)

        with open(filepath, "r", encoding=encoding, errors="replace") as f:
            lines = f.readlines()

        total = len(lines)

        for line in lines:
            stripped = line.strip()

            # 多行注释中
            if in_multiline_comment:
                comments += 1
                if current_ml_end and current_ml_end in stripped:
                    in_multiline_comment = False
                continue

            # 多行注释开始（主标记）
            if ml_start and stripped.startswith(ml_start):
                comments += 1
                if ml_end and ml_end in stripped[len(ml_start):]:
                    pass  # 单行内闭合
                else:
                    in_multiline_comment = True
                    current_ml_end = ml_end
                continue

            # 多行注释开始（备选标记，如 Python 的 '''）
            if ml_alt_start and stripped.startswith(ml_alt_start):
                comments += 1
                if ml_alt_end and ml_alt_end in stripped[len(ml_alt_start):]:
                    pass
                else:
                    in_multiline_comment = True
                    current_ml_end = ml_alt_end
                continue

            # 单行注释
            if any(stripped.startswith(sc) for sc in single_comments):
                comments += 1
                continue

            # 空行
            if stripped == "":
                blanks += 1
                continue

            # import / pragma
            if any(stripped.startswith(kw) for kw in import_kw):
                imports += 1
                continue

            # 行内注释检测
            for sc in single_comments:
                idx = stripped.find(sc)
                if idx > 0:
                    # 简单检查：不在字符串内（粗略判断）
                    before = stripped[:idx]
                    if before.count('"') % 2 == 0 and before.count("'") % 2 == 0:
                        inline_comments += 1
                        break

            # 圈复杂度：统计分支关键字
            if branch_kw:
                words = re.findall(r'\b\w+\b', stripped)
                for w in words:
                    if w in branch_kw:
                        complexity += 1

            # block 去重（仅对有 block_end 的语言）
            if block_end and block_kw:
                first_word = stripped.split()[0] if stripped.split() else ""
                if not in_block and first_word in block_kw:
                    in_block = True
                    block_depth = 0
                    block_code = ""
                    block_lines = 0
                    block_type = first_word

                if in_block:
                    block_lines += 1
                    block_code += line
                    block_depth += line.count("{") - line.count("}")
                    if stripped.startswith(block_end) and block_depth <= 0:
                        in_block = False
                        if self._is_repeat(block_code) or block_type in skip_types:
                            repeat += block_lines
                        block_code = ""
                        block_lines = 0

        pure_code = total - comments - blanks - imports
        dedup_code = pure_code - repeat

        return FileResult(
            filename=filename,
            filepath=filepath,
            language=lang,
            total=total,
            comments=comments,
            blanks=blanks,
            imports=imports,
            pure_code=pure_code,
            dedup_code=dedup_code,
            inline_comments=inline_comments,
            complexity=complexity,
            sha256=file_hash,
        )

    def _is_repeat(self, code: str) -> bool:
        """检查代码块是否重复（使用 md5 替代内置 hash，避免 hash randomization）。"""
        code_hash = hashlib.md5(code.encode("utf-8", errors="replace")).hexdigest()
        if code_hash in self._code_hashes:
            return True
        self._code_hashes.add(code_hash)
        return False

    @staticmethod
    def _sha256(filepath: str) -> str:
        """计算文件 SHA256 哈希值。"""
        h = hashlib.sha256()
        with open(filepath, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                h.update(chunk)
        return h.hexdigest()
