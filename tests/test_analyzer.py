"""
CodeAnalyzer 核心分析逻辑的单元测试。
"""

import os
import tempfile
import shutil

import pytest

from ctw.analyzer import CodeAnalyzer, FileResult
from ctw.languages import LANG_PROFILES, EXT_TO_LANG


class TestLanguageConfig:
    """语言配置测试。"""

    def test_all_profiles_have_required_keys(self):
        required_keys = [
            "extensions", "single_line_comments",
            "multi_line_comment_start", "multi_line_comment_end",
            "import_keywords", "block_keywords",
            "skip_block_types", "block_end", "branch_keywords",
        ]
        for lang, profile in LANG_PROFILES.items():
            for key in required_keys:
                assert key in profile, f"{lang} 缺少 {key}"

    def test_ext_to_lang_mapping(self):
        assert EXT_TO_LANG[".py"] == "python"
        assert EXT_TO_LANG[".sol"] == "solidity"
        assert EXT_TO_LANG[".js"] == "javascript"
        assert EXT_TO_LANG[".ts"] == "typescript"
        assert EXT_TO_LANG[".go"] == "go"
        assert EXT_TO_LANG[".rs"] == "rust"
        assert EXT_TO_LANG[".kt"] == "kotlin"
        assert EXT_TO_LANG[".swift"] == "swift"
        assert EXT_TO_LANG[".rb"] == "ruby"
        assert EXT_TO_LANG[".php"] == "php"
        assert EXT_TO_LANG[".sh"] == "shell"
        assert EXT_TO_LANG[".sql"] == "sql"
        assert EXT_TO_LANG[".cs"] == "csharp"
        assert EXT_TO_LANG[".dart"] == "dart"
        assert EXT_TO_LANG[".lua"] == "lua"

    def test_no_duplicate_extensions(self):
        all_exts = []
        for lang, profile in LANG_PROFILES.items():
            for ext in profile["extensions"]:
                all_exts.append((ext, lang))
        ext_set = {}
        for ext, lang in all_exts:
            if ext in ext_set:
                pytest.fail(f"扩展名 {ext} 在 {ext_set[ext]} 和 {lang} 中重复")
            ext_set[ext] = lang


class TestCodeAnalyzer:
    """CodeAnalyzer 核心功能测试。"""

    @pytest.fixture
    def tmp_dir(self):
        d = tempfile.mkdtemp()
        yield d
        shutil.rmtree(d)

    def _write_file(self, directory, filename, content):
        filepath = os.path.join(directory, filename)
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(content)
        return filepath

    def test_python_basic(self, tmp_dir):
        self._write_file(tmp_dir, "hello.py", """# This is a comment
import os

def hello():
    print("hello")

# Another comment
""")
        analyzer = CodeAnalyzer(target_dir=tmp_dir, languages=["python"], max_workers=1)
        results = analyzer.run()
        assert len(results) == 1
        r = results[0]
        assert r.filename == "hello.py"
        assert r.language == "python"
        assert r.comments == 2  # two # comments
        assert r.imports == 1   # import os
        assert r.blanks >= 1
        assert r.total == 7

    def test_python_triple_quote_docstring(self, tmp_dir):
        self._write_file(tmp_dir, "doc.py", '''"""
This is a docstring.
Multiple lines.
"""

def foo():
    pass
''')
        analyzer = CodeAnalyzer(target_dir=tmp_dir, languages=["python"], max_workers=1)
        results = analyzer.run()
        assert len(results) == 1
        r = results[0]
        assert r.comments == 4  # """ line, 2 content lines, """ line

    def test_python_single_quote_docstring(self, tmp_dir):
        content = "'''\nThis is also a docstring.\n'''\n\nx = 1\n"
        self._write_file(tmp_dir, "doc2.py", content)
        analyzer = CodeAnalyzer(target_dir=tmp_dir, languages=["python"], max_workers=1)
        results = analyzer.run()
        assert len(results) == 1
        r = results[0]
        assert r.comments == 3  # ''' line, content, ''' line

    def test_javascript_basic(self, tmp_dir):
        self._write_file(tmp_dir, "app.js", """// Single line comment
import React from 'react';

/* Multi
   line
   comment */

function hello() {
    if (true) {
        console.log("hi");
    }
}
""")
        analyzer = CodeAnalyzer(target_dir=tmp_dir, languages=["javascript"], max_workers=1)
        results = analyzer.run()
        assert len(results) == 1
        r = results[0]
        assert r.comments == 4  # // + /* + line + */
        assert r.imports == 1
        assert r.complexity >= 1  # if

    def test_inline_comment_detection(self, tmp_dir):
        self._write_file(tmp_dir, "inline.py", """x = 1  # inline comment
y = 2
z = "hello # not a comment"
""")
        analyzer = CodeAnalyzer(target_dir=tmp_dir, languages=["python"], max_workers=1)
        results = analyzer.run()
        assert len(results) == 1
        r = results[0]
        assert r.inline_comments >= 1

    def test_complexity_counting(self, tmp_dir):
        self._write_file(tmp_dir, "complex.py", """def foo():
    if x:
        for i in range(10):
            while True:
                if y:
                    break
    try:
        pass
    except:
        pass
""")
        analyzer = CodeAnalyzer(target_dir=tmp_dir, languages=["python"], max_workers=1)
        results = analyzer.run()
        assert len(results) == 1
        r = results[0]
        # if, for, while, if, try, except = 6
        assert r.complexity == 6

    def test_exclude_dirs(self, tmp_dir):
        sub = os.path.join(tmp_dir, "vendor")
        os.makedirs(sub)
        self._write_file(tmp_dir, "main.py", "x = 1\n")
        self._write_file(sub, "lib.py", "y = 2\n")
        analyzer = CodeAnalyzer(
            target_dir=tmp_dir,
            languages=["python"],
            exclude_dirs={"vendor"},
            max_workers=1,
        )
        results = analyzer.run()
        assert len(results) == 1
        assert results[0].filename == "main.py"

    def test_include_pattern(self, tmp_dir):
        self._write_file(tmp_dir, "test_foo.py", "x = 1\n")
        self._write_file(tmp_dir, "main.py", "y = 2\n")
        analyzer = CodeAnalyzer(
            target_dir=tmp_dir,
            languages=["python"],
            include_pattern=r"test_.*",
            max_workers=1,
        )
        results = analyzer.run()
        assert len(results) == 1
        assert results[0].filename == "test_foo.py"

    def test_file_dedup(self, tmp_dir):
        """相同内容的文件应该被去重。"""
        content = "x = 1\ny = 2\n"
        sub1 = os.path.join(tmp_dir, "a")
        sub2 = os.path.join(tmp_dir, "b")
        os.makedirs(sub1)
        os.makedirs(sub2)
        self._write_file(sub1, "same.py", content)
        self._write_file(sub2, "same.py", content)
        analyzer = CodeAnalyzer(target_dir=tmp_dir, languages=["python"], max_workers=1)
        results = analyzer.run()
        assert len(results) == 1

    def test_empty_directory(self, tmp_dir):
        analyzer = CodeAnalyzer(target_dir=tmp_dir, languages=["python"], max_workers=1)
        results = analyzer.run()
        assert len(results) == 0

    def test_unsupported_language_warning(self, tmp_dir, capsys):
        analyzer = CodeAnalyzer(target_dir=tmp_dir, languages=["foobar"], max_workers=1)
        captured = capsys.readouterr()
        assert "不支持的语言" in captured.out

    def test_ctwignore(self, tmp_dir):
        """测试 .ctwignore 文件。"""
        sub = os.path.join(tmp_dir, "ignored_dir")
        os.makedirs(sub)
        self._write_file(tmp_dir, ".ctwignore", "ignored_dir\n")
        self._write_file(tmp_dir, "main.py", "x = 1\n")
        self._write_file(sub, "hidden.py", "y = 2\n")
        analyzer = CodeAnalyzer(target_dir=tmp_dir, languages=["python"], max_workers=1)
        results = analyzer.run()
        assert len(results) == 1
        assert results[0].filename == "main.py"

    def test_solidity_basic(self, tmp_dir):
        self._write_file(tmp_dir, "Token.sol", """// SPDX-License-Identifier: MIT
pragma solidity ^0.8.0;

import "@openzeppelin/contracts/token/ERC20/ERC20.sol";

contract Token is ERC20 {
    constructor() ERC20("Token", "TKN") {
        if (msg.sender != address(0)) {
            _mint(msg.sender, 1000);
        }
    }
}
""")
        analyzer = CodeAnalyzer(target_dir=tmp_dir, languages=["solidity"], max_workers=1)
        results = analyzer.run()
        assert len(results) == 1
        r = results[0]
        assert r.language == "solidity"
        assert r.comments == 1  # // SPDX
        assert r.imports == 2   # pragma + import

    def test_multiple_languages(self, tmp_dir):
        self._write_file(tmp_dir, "main.py", "x = 1\n")
        self._write_file(tmp_dir, "app.js", "let x = 1;\n")
        self._write_file(tmp_dir, "main.go", "package main\n")
        analyzer = CodeAnalyzer(target_dir=tmp_dir, languages=["python", "javascript", "go"], max_workers=1)
        results = analyzer.run()
        assert len(results) == 3
        langs = {r.language for r in results}
        assert langs == {"python", "javascript", "go"}

    def test_parallel_vs_serial(self, tmp_dir):
        """并行和串行结果应一致。"""
        for i in range(5):
            self._write_file(tmp_dir, f"file{i}.py", f"x{i} = {i}\n")

        serial = CodeAnalyzer(target_dir=tmp_dir, languages=["python"], max_workers=1)
        serial_results = serial.run()

        parallel = CodeAnalyzer(target_dir=tmp_dir, languages=["python"], max_workers=4)
        parallel_results = parallel.run()

        assert len(serial_results) == len(parallel_results)
        serial_totals = sum(r.total for r in serial_results)
        parallel_totals = sum(r.total for r in parallel_results)
        assert serial_totals == parallel_totals


class TestFileResult:
    """FileResult 数据类测试。"""

    def test_to_list(self):
        r = FileResult(
            filename="test.py",
            filepath="/tmp/test.py",
            language="python",
            total=100,
            comments=20,
            blanks=10,
            imports=5,
            pure_code=65,
            dedup_code=60,
            inline_comments=3,
            complexity=8,
            sha256="abc123",
        )
        lst = r.to_list()
        assert lst[0] == "test.py"
        assert lst[1] == 100
        assert lst[-1] == "abc123"
        assert len(lst) == 10
