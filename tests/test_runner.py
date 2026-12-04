"""Regression checks for exact comparison and student-readable feedback."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import runner


def definition(**overrides):
    return dict(name="sample", command=["/bin/sh", "answer.sh"], stdin="",
                stdout="hello\n", stderr="", exit=0, no_out=False,
                extras={}, **overrides)


class FeedbackTests(unittest.TestCase):
    def test_exact_output_passes(self):
        self.assertEqual(runner.compare(definition(), 0, b"hello\n", b""), [])

    def test_multiple_changed_lines_are_shown(self):
        text = "\n".join(runner.compare(definition(), 0, b"wrong\nalso wrong\n", b""))
        self.assertIn("-wrong", text)
        self.assertIn("-also wrong", text)
        self.assertIn("+hello", text)

    def test_missing_final_newline(self):
        text = "\n".join(runner.compare(definition(), 0, b"hello", b""))
        self.assertIn("Missing newline", text)
        self.assertIn("No newline at end of file", text)

    def test_extra_final_newline(self):
        text = "\n".join(runner.compare(definition(), 0, b"hello\n\n", b""))
        self.assertIn("Extra newline", text)

    def test_whitespace_is_visible(self):
        text = "\n".join(runner.compare(definition(), 0, b"hello \n", b""))
        self.assertIn("Whitespace differs", text)
        self.assertIn("-hello·", text)

    def test_empty_stdout_and_unexpected_stderr(self):
        text = "\n".join(runner.compare(definition(), 1, b"", b"compiler failed\n"))
        self.assertIn("Exit status: expected 0, got 1", text)
        self.assertIn("produced no stdout", text)
        self.assertIn("-compiler failed", text)

    def test_terminal_escape_is_not_emitted(self):
        text = "\n".join(runner.compare(definition(), 0, b"\x1b[2J\n", b""))
        self.assertNotIn("\x1b", text)
        self.assertIn("\\x1b", text)

    def test_exact_bytes_crlf_and_nul(self):
        self.assertTrue(runner.compare(definition(), 0, b"hello\r\n", b""))
        text = "\n".join(runner.compare(definition(), 0, b"hello\x00\n", b""))
        self.assertIn("-hello\\x00", text)

    def test_staged_program_and_report(self):
        result = runner.run_test(definition(), {"answer.sh": "printf 'hello\\n'\n"})
        self.assertTrue(result["passed"], result)
        self.assertIn("Test sample - passed", runner.report([result]))

    def test_failure_report_keeps_diff_lines_indented(self):
        result = runner.run_test(definition(), {"answer.sh": "printf 'wrong\\n'\n"})
        text = runner.report([result])
        self.assertIn("\n  -wrong\n  +hello", text)
        self.assertIn("0 tests passed, 1 tests failed", text)

    def test_no_output_mode_checks_status_only(self):
        test = definition()
        test["no_out"] = True
        self.assertEqual(runner.compare(test, 0, b"anything", b"anything"), [])
        self.assertTrue(runner.compare(test, 2, b"", b"failed"))

    def test_long_diffs_are_bounded(self):
        text = "\n".join(runner.compare(definition(), 0, b"x\n" * 1000, b""))
        self.assertIn("remaining differences omitted", text)
        self.assertLess(len(text.splitlines()), 50)

    def test_color_is_opt_in_for_saved_feedback(self):
        results = [{"name": "sample", "passed": False, "errors": ["-wrong\n+hello"]}]
        self.assertNotIn("\033", runner.report(results))
        self.assertIn("\033[31m-wrong", runner.report(results, color=True))


if __name__ == "__main__":
    unittest.main()
