import csv
import json
import os
from pathlib import Path
import pwd
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import progress
import store


def submission(number=1, public=None, mark=None, submitted="2026-11-21T23:30:00+00:00"):
    return dict(username="alex", activity="lab03_loops", number=number,
                public=[2, 2] if public is None else public, mark=mark, submitted=submitted)


CATALOG = {"lab03_loops": dict(activity="lab03_loops", title="Loops", week=3, kind="core"),
           "lab04_grid": dict(activity="lab04_grid", title="Grid", week=4, kind="core")}


class ProgressTests(unittest.TestCase):
    def test_legacy_summary_and_sydney_timezone(self):
        records = progress.students({"lab03_loops": [submission()]}, CATALOG, through_week=3)
        row = records[0]["exercises"][0]
        self.assertEqual(row["state"], "public_pass")
        self.assertEqual(row["first_submitted"], "22 Nov 2026, 10:30:00 AEDT")
        self.assertEqual(records[0]["core_exercises"], 1)

    def test_roster_includes_non_submitters_and_excludes_tutors(self):
        records = progress.students({"lab03_loops": [submission()]}, CATALOG,
                                    roster={"sam": "Sam"}, through_week=3)
        self.assertEqual([r["username"] for r in records], ["sam"])
        self.assertEqual(records[0]["exercises"][0]["state"], "no_submission")

    def test_unregistered_exercise_is_not_missing_work(self):
        records = progress.students({}, CATALOG, roster={"sam": "Sam"})
        self.assertEqual(records[0]["core_unavailable"], 2)
        self.assertEqual(records[0]["core_no_submission"], 0)

    def test_zero_tests_do_not_count_as_passing(self):
        record = progress.students({"lab03_loops": [submission(public=[0, 0])]})[0]
        self.assertEqual(record["exercises"][0]["state"], "submitted_unchecked")

    def test_latest_regression_preserves_first_public_pass(self):
        rows = [submission(2, public=[1, 2], submitted="2026-11-22T01:00:00+00:00"), submission()]
        row = progress.students({"lab03_loops": rows})[0]["exercises"][0]
        self.assertEqual(row["state"], "public_partial")
        self.assertEqual(row["attempts"], 2)
        self.assertEqual(row["latest_version"], 2)
        self.assertIn("10:30:00", row["first_public_pass"])

    def test_released_result_takes_precedence_for_same_version(self):
        row = submission(mark=[{"passed": False}, {"passed": True}])
        record = progress.students({"lab03_loops": [row]})[0]
        self.assertEqual(record["exercises"][0]["state"], "released_partial")
        self.assertEqual(record["core_public_pass"], 0)

    def test_older_marks_do_not_verify_newer_submission(self):
        rows = [submission(mark=[{"passed": True}]), submission(number=2)]
        record = progress.students({"lab03_loops": rows})[0]
        self.assertEqual(record["exercises"][0]["state"], "public_pass")

    def test_unknown_dates_are_not_invented(self):
        row = submission(submitted=None)
        record = progress.students({"lab03_loops": [row]})[0]["exercises"][0]
        self.assertEqual(record["first_submitted"], "Unknown (not recorded)")
        self.assertIn("timezone not recorded", progress.timestamp("2026-11-21T10:00:00", progress.ZoneInfo("Australia/Sydney")))

    def test_extension_does_not_enter_core_counts(self):
        catalog = {"extra": dict(activity="extra", title="Extra", week=3, kind="extension")}
        record = progress.students({"extra": []}, catalog, roster={"sam": "Sam"})[0]
        self.assertEqual(record["core_exercises"], 0)

    def test_export_is_private_escaped_and_keeps_all_versions(self):
        snapshot = {"lab03_loops": [submission(), submission(2, public=[1, 2])]}
        before = json.dumps(snapshot)
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "reports"
            count = progress.export(snapshot, output, catalog=CATALOG,
                                    roster={"alex": "<script>bad</script>"}, through_week=3)
            self.assertEqual(count, 1)
            self.assertEqual(os.stat(output).st_mode & 0o777, 0o700)
            self.assertTrue(all(os.stat(p).st_mode & 0o077 == 0 for p in output.iterdir()))
            text = (output / "alex.html").read_text()
            self.assertNotIn("<script>", text)
            self.assertIn("&lt;script&gt;", text)
            with (output / "submissions.csv").open() as source:
                self.assertEqual(len(list(csv.DictReader(source))), 2)
            with self.assertRaises(ValueError):
                progress.export(snapshot, output)
        self.assertEqual(json.dumps(snapshot), before)

    def test_csv_names_are_not_executable_formulas(self):
        self.assertEqual(progress.csv_value(" =1+1"), "' =1+1")

    def test_catalog_and_roster_validation(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "roster.csv"
            path.write_text("username,name\nalex,Alex\nalex,Another\n")
            with self.assertRaises(ValueError):
                progress.read_roster(path)
            path.write_text("username,name\n../alex,Alex\n")
            with self.assertRaises(ValueError):
                progress.read_roster(path)

    def test_report_reads_old_course_without_migration(self):
        # Real Unix socket, existing storage layout and CLI. No dcc required.
        cli = Path(__file__).resolve().parents[1] / "C101"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            course = root / "course"
            user = pwd.getpwuid(os.getuid()).pw_name
            store.setup(course, user)
            store.create_activity(course, "lab03_loops", {})
            store.save_submission(course / "activities/lab03_loops", user,
                                  {"answer.c": "// Existing Week 3 submission\n"}, [1, 2])
            original = {str(p.relative_to(course)): p.read_bytes() for p in course.rglob("*") if p.is_file()}
            socket = root / "service.sock"
            env = dict(os.environ, C101_SOCKET=str(socket))
            service = subprocess.Popen([str(cli), "admin", "serve", "--data", str(course),
                                        "--socket", str(socket)], env=env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            try:
                for _ in range(100):
                    if socket.exists():
                        break
                    if service.poll() is not None:
                        self.fail(service.stderr.read().decode())
                    time.sleep(.01)
                result = subprocess.run([str(cli), "admin", "reports", "--output", str(root / "reports")],
                                        env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue((root / "reports" / f"{user}.html").is_file())
                for path, contents in original.items():
                    self.assertEqual((course / path).read_bytes(), contents)
                (course / "staff").write_text("")
                blocked_output = root / "student-export"
                result = subprocess.run([str(cli), "admin", "reports", "--output", str(blocked_output)],
                                        env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 1)
                self.assertIn("staff access", result.stderr)
                self.assertFalse(blocked_output.exists())
            finally:
                service.terminate()
                service.wait(timeout=5)
                service.stderr.close()


if __name__ == "__main__":
    unittest.main()
