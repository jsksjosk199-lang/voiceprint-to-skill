"""Only invented text and isolated temporary folders. No installed skills or real corpora."""
from contextlib import redirect_stdout
import importlib.util
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "references" / "template-stat-script.py"
SPEC = importlib.util.spec_from_file_location("corpus_stats", SCRIPT)
stats = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(stats)


class CoverageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def put(self, name, text):
        path = self.root / name
        path.write_bytes(text.encode("utf-8") if isinstance(text, str) else text)
        return path

    def run_cli(self, *args, status=0):
        env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        res = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *map(str, args)],
            cwd=self.root, env=env, capture_output=True, encoding="utf-8", timeout=45,
        )
        self.assertEqual(res.returncode, status, res.stderr)
        return res

    def test_six_files_count_only_two_distinct_texts(self):
        for name, body in stats.DEMO.items():
            self.put(name, body)
        snapshot = lambda: {p.name: p.read_bytes() for p in self.root.iterdir()}
        original = snapshot()
        result = self.run_cli(self.root)
        self.assertIn("文件数:2  断句单元:5  纯中文字符:30", result.stdout)
        self.assertIn("大家: 1\n", result.stdout)
        self.assertIn("记得:2\n", result.stdout)
        listed = json.loads(self.run_cli(self.root, "--list-files").stdout)
        self.assertEqual(listed["files"][1]["duplicate_of"], "01-讲解.txt")
        self.assertEqual(listed["excluded"], dict(readme=1, summary=1, empty=1, duplicate=1, link=0))
        self.assertEqual(snapshot(), original)

    def test_demo_does_not_scan_the_current_folder(self):
        self.put("bad.txt", b"\xff")
        result = json.loads(self.run_cli("--demo", "--counts-only").stdout)
        self.assertEqual((result["txt_entries"], result["included_files"], result["body_lines"]), (6, 2, 5))
        self.assertNotIn("files", result)
        self.run_cli("--demo", self.root, status=2)

    def test_same_text_under_different_headers_and_encodings(self):
        self.put("b.txt", "标题：练习\nUP主: 示例\n同一句。\n下一句。\n")
        self.put("A.TXT", "\ufeff字幕来源：虚构\r\n同一句。 \r\n\r\n 下一句。\r\n")
        counts, rows, body = stats.scan(self.root)
        self.assertEqual(rows[1]["duplicate_of"], "A.TXT")
        self.assertEqual(body, ["同一句。", "下一句。"])
        self.assertEqual(counts["included_files"], 1)
        changed, _, doubled = stats.scan(self.root, keep_duplicates=True)
        self.assertEqual(changed["included_files"], 2)
        self.assertEqual(doubled, body * 2)

    def test_line_breaks_punctuation_and_internal_repeats_are_significant(self):
        self.put("1.txt", "好。\n好。")
        self.put("2.txt", "好。好。")
        self.put("3.txt", "好。\n好！")
        counts, _, body = stats.scan(self.root)
        self.assertEqual(counts["included_files"], 3)
        self.assertEqual(body, ["好。", "好。", "好。好。", "好。", "好！"])

    def test_only_explicit_summary_markers_count(self):
        self.put("summary.TXT", b"\xff")
        self.put("clip.摘要.txt", "简介")
        self.put("first.txt", "\ufeff标题: 测试\n材料类型: AI 摘要\n忽略。")
        self.put("second.txt", "====\n语料类型：Summary\n忽略。")
        self.put("如何写摘要.txt", "正文提到摘要。\n材料类型：摘要")
        self.put("summary-writing.txt", "语料类型：正文\nSummary tips")
        counts, _, body = stats.scan(self.root)
        self.assertEqual(counts["excluded"]["summary"], 4)
        self.assertEqual(counts["included_files"], 2)
        self.assertIn("材料类型：摘要", body)
        self.assertIn("Summary tips", body)

    def test_no_cross_file_or_cross_line_bigrams(self):
        self.put("1.txt", "大\n家\n你，我。")
        self.put("2.txt", "们都来了吧！”")
        stream = StringIO()
        with redirect_stdout(stream):
            self.assertTrue(stats.analyze(self.root))
        result = stream.getvalue()
        self.assertNotIn("大家:", result)
        self.assertNotIn("你我:", result)
        self.assertIn("我们:0(", result)
        self.assertIn("'吧': 1", result)

    def test_counts_only_omits_names_text_and_phrases(self):
        self.put("sensitive_001.txt", "虚构稿件。大家现在开始。")
        res = self.run_cli(self.root, "--counts-only")
        self.assertFalse(res.stderr)
        self.assertNotIn("sensitive", res.stdout)
        self.assertNotIn("大家", res.stdout)
        self.assertNotIn("虚构", res.stdout)
        self.assertEqual(json.loads(res.stdout)["included_files"], 1)
        self.run_cli(self.root, "--counts-only", "--list-files", status=2)

    def test_invalid_utf8_stops_instead_of_reporting_partial_totals(self):
        self.put("a.txt", "第一份")
        self.put("unreadable.txt", b"\xff")
        res = self.run_cli(self.root, "--counts-only", status=1)
        self.assertFalse(res.stdout)
        self.assertIn("UTF-8", res.stderr)
        self.assertNotIn("unreadable", res.stderr)
        self.assertNotIn(str(self.root), res.stderr)

    def test_skipped_entries_and_empty_corpus(self):
        self.put("README.txt", b"\xff")
        self.put("沉默.txt", "标题：无正文\n====\n")
        self.put("other.srt", "其他格式")
        (self.root / "subfolder").mkdir()
        self.put("subfolder/ignored.txt", "内部")
        report = json.loads(self.run_cli(self.root, "--counts-only", status=1).stdout)
        self.assertEqual(report["txt_entries"], 2)
        self.assertEqual(report["included_files"], 0)
        self.assertEqual(report["body_lines"], 0)
        self.assertIn("没有可统计的正文", self.run_cli(self.root, status=1).stderr)

    def test_link_entries_are_not_read(self):
        self.put("link.txt", b"\xff")
        with patch.object(Path, "is_symlink", return_value=True):
            counts, _, body = stats.scan(self.root)
        self.assertEqual(counts["excluded"]["link"], 1)
        self.assertFalse(body)

    def test_no_chinese_denominator(self):
        path = self.put("sample.txt", "Two short sentences.\nOne more.")
        self.assertEqual(stats.read_body(path), ["Two short sentences.", "One more."])
        self.assertIn("无中文字符", self.run_cli(self.root).stdout)


if __name__ == "__main__":
    unittest.main()
