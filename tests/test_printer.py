"""
printer 模块的单元测试。
"""

import json

import pytest

from ctw.analyzer import FileResult
from ctw.printer import _sort_results, _top_n, _result_to_row, print_results


def _make_result(name="test.py", lang="python", total=100, code=60, dedup=55, comments=10, blanks=5, complexity=3):
    return FileResult(
        filename=name, filepath=f"/tmp/{name}", language=lang,
        total=total, comments=comments, blanks=blanks, imports=5,
        pure_code=code, dedup_code=dedup, inline_comments=2,
        complexity=complexity, sha256="abc123",
    )


class TestSortResults:
    def test_sort_by_total(self):
        results = [_make_result(total=50), _make_result(total=100), _make_result(total=75)]
        sorted_r = _sort_results(results, "total")
        assert sorted_r[0].total == 100
        assert sorted_r[-1].total == 50

    def test_sort_by_code(self):
        results = [_make_result(code=30), _make_result(code=80), _make_result(code=50)]
        sorted_r = _sort_results(results, "code")
        assert sorted_r[0].pure_code == 80

    def test_sort_by_name(self):
        results = [_make_result(name="c.py"), _make_result(name="a.py"), _make_result(name="b.py")]
        sorted_r = _sort_results(results, "name")
        assert sorted_r[0].filename == "a.py"

    def test_sort_by_none(self):
        results = [_make_result(name="a.py"), _make_result(name="b.py")]
        sorted_r = _sort_results(results, None)
        assert sorted_r == results

    def test_sort_by_complexity(self):
        results = [_make_result(complexity=1), _make_result(complexity=10), _make_result(complexity=5)]
        sorted_r = _sort_results(results, "complexity")
        assert sorted_r[0].complexity == 10


class TestTopN:
    def test_top_3(self):
        results = [_make_result() for _ in range(10)]
        top = _top_n(results, 3)
        assert len(top) == 3

    def test_top_none(self):
        results = [_make_result() for _ in range(5)]
        top = _top_n(results, None)
        assert len(top) == 5

    def test_top_larger_than_list(self):
        results = [_make_result() for _ in range(3)]
        top = _top_n(results, 10)
        assert len(top) == 3


class TestResultToRow:
    def test_with_hash(self):
        r = _make_result()
        row = _result_to_row(r, show_hash=True)
        assert len(row) == 11
        assert row[-1] == "abc123"

    def test_without_hash(self):
        r = _make_result()
        row = _result_to_row(r, show_hash=False)
        assert len(row) == 10


class TestPrintResults:
    def test_json_output(self, capsys):
        results = [_make_result(name="a.py"), _make_result(name="b.py", lang="javascript")]
        print_results(results, output_format="json")
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert "files" in data
        assert "summary" in data
        assert data["summary"]["file_count"] == 2

    def test_json_grouped(self, capsys):
        results = [
            _make_result(name="a.py", lang="python"),
            _make_result(name="b.js", lang="javascript"),
        ]
        print_results(results, output_format="json", group_by_lang=True)
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert "python" in data
        assert "javascript" in data

    def test_csv_output(self, capsys):
        results = [_make_result()]
        print_results(results, output_format="csv")
        captured = capsys.readouterr()
        lines = captured.out.strip().split("\n")
        assert len(lines) == 2  # header + 1 row
        assert "文件名" in lines[0]

    def test_empty_results(self, capsys):
        print_results([], output_format="table")
        captured = capsys.readouterr()
        assert "未找到" in captured.out

    def test_empty_results_quiet(self, capsys):
        print_results([], output_format="table", quiet=True)
        captured = capsys.readouterr()
        assert captured.out == ""
