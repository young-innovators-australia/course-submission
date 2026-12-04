"""Read existing submission summaries and export private student reports."""
import csv
from datetime import datetime, timezone
import html
import json
import os
from pathlib import Path
import tempfile
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import store

LABELS = {
    "released_pass": "Released tests passed",
    "released_partial": "Released tests need attention",
    "public_pass": "Public tests passed (unverified)",
    "public_partial": "Public tests need attention (unverified)",
    "submitted_unchecked": "Submitted; no test result recorded",
    "no_submission": "No submission recorded",
    "unavailable": "Not registered in C101",
}


def read_csv(path, required):
    with Path(path).open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if not required <= set(reader.fieldnames or []):
            raise ValueError(f"{path}: required CSV columns: {', '.join(sorted(required))}")
        return [{k: (v or "").strip() for k, v in row.items() if k is not None}
                for row in reader if any(row.values())]


def read_catalog(path):
    catalog = {}
    for row in read_csv(path, {"activity", "week", "title", "kind"}):
        activity = store.name(row["activity"])
        if activity in catalog:
            raise ValueError(f"Duplicate catalog activity: {activity}")
        week = int(row["week"])
        if week < 1 or row["kind"] not in {"core", "practice", "extension"}:
            raise ValueError(f"Invalid week or kind for {activity}")
        catalog[activity] = dict(activity=activity, week=week,
                                 title=row["title"] or activity, kind=row["kind"])
    return catalog


def read_roster(path):
    roster = {}
    for row in read_csv(path, {"username", "name"}):
        username = store.name(row["username"])
        if username in roster:
            raise ValueError(f"Duplicate roster username: {username}")
        roster[username] = row["name"] or username
    return roster


def public_counts(row):
    counts = row.get("public")
    if (isinstance(counts, list) and len(counts) == 2
            and all(type(n) is int and n >= 0 for n in counts)
            and counts[0] <= counts[1] and counts[1] > 0):
        return counts
    return None


def released_counts(row):
    marks = row.get("mark")
    if not isinstance(marks, list) or not marks:
        return None
    if not all(isinstance(mark, dict) and type(mark.get("passed")) is bool for mark in marks):
        return None
    return [sum(mark["passed"] for mark in marks), len(marks)]


def result_text(counts):
    return f"{counts[0]}/{counts[1]}" if counts else "Not recorded"


def timestamp(value, zone):
    if not value:
        return "Unknown (not recorded)"
    try:
        date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError, AttributeError):
        return "Unknown (invalid timestamp)"
    if date.tzinfo is None:
        return f"{value} (timezone not recorded)"
    return date.astimezone(zone).strftime("%d %b %Y, %H:%M:%S %Z")


def exercise_record(item, rows, registered, zone):
    attempts = sorted(rows, key=lambda row: row["number"])
    record = dict(item, attempts=len(attempts), latest_version="",
                  first_submitted="Not submitted", latest_submitted="Not submitted",
                  first_public_pass="Not recorded", public_tests="Not recorded",
                  released_tests="Not recorded", state="no_submission" if registered else "unavailable")
    if not attempts:
        return record
    latest = attempts[-1]
    public = public_counts(latest)
    released = released_counts(latest)
    state = "submitted_unchecked"
    if released:
        state = "released_pass" if released[0] == released[1] else "released_partial"
    elif public:
        state = "public_pass" if public[0] == public[1] else "public_partial"
    first_pass = next((row for row in attempts if public_counts(row)
                       and public_counts(row)[0] == public_counts(row)[1]), None)
    record.update(latest_version=latest["number"], state=state,
                  first_submitted=timestamp(attempts[0].get("submitted"), zone),
                  latest_submitted=timestamp(latest.get("submitted"), zone),
                  first_public_pass=timestamp(first_pass.get("submitted"), zone) if first_pass else "Not recorded",
                  public_tests=result_text(public), released_tests=result_text(released))
    return record


def students(snapshot, catalog=None, roster=None, through_week=None, student=None, zone=None):
    """Build factual records; a supplied roster explicitly selects the cohort."""
    zone = zone or ZoneInfo("Australia/Sydney")
    if through_week is not None and catalog is None:
        raise ValueError("--through-week requires --catalog")
    items = catalog if catalog is not None else {
        activity: dict(activity=activity, week="", title=activity, kind="core")
        for activity in snapshot}
    items = [item for item in items.values()
             if through_week is None or item["week"] <= through_week]
    # Stable sorting preserves the tutor's exercise order within each week.
    items.sort(key=lambda item: item["week"])
    if not items:
        raise ValueError("No exercises match this report")
    names = dict(roster) if roster is not None else {
        row["username"]: row["username"] for activity in snapshot.values() for row in activity}
    if student:
        store.name(student)
        if roster is not None and student not in roster:
            raise ValueError("Requested student is not in the supplied roster")
        names = {student: names.get(student, student)}
    if not names:
        raise ValueError("No students found; supply --roster to include students with no submissions")
    results = []
    for username, name in sorted(names.items()):
        store.name(username)
        records = [exercise_record(item, [row for row in snapshot.get(item["activity"], [])
                                         if row["username"] == username],
                                   item["activity"] in snapshot, zone) for item in items]
        core = [record for record in records if record["kind"] == "core"]
        results.append(dict(username=username, name=name, exercises=records,
                            core_exercises=len(core),
                            core_submitted=sum(record["attempts"] > 0 for record in core),
                            core_released_pass=sum(record["state"] == "released_pass" for record in core),
                            core_public_pass=sum(record["state"] == "public_pass" for record in core),
                            core_no_submission=sum(record["state"] == "no_submission" for record in core),
                            core_unavailable=sum(record["state"] == "unavailable" for record in core)))
    return results


def html_report(student, generated, timezone_name):
    escape = lambda value: html.escape(str(value))
    body = []
    for record in student["exercises"]:
        week = f'Week {record["week"]} · ' if record["week"] != "" else ""
        body.append(f'''<tr><th scope="row"><span class="meta">{escape(week)}{escape(record['kind'])}</span><br>
{escape(record['title'])}<br><code>{escape(record['activity'])}</code></th>
<td><strong>{escape(LABELS[record['state']])}</strong><br>
Public: {escape(record['public_tests'])}<br>Released: {escape(record['released_tests'])}</td>
<td>{record['attempts']} submission(s)<br>Latest version: {escape(record['latest_version'] or '—')}<br>
First: {escape(record['first_submitted'])}<br>Latest: {escape(record['latest_submitted'])}</td>
<td>{escape(record['first_public_pass'])}</td></tr>''')
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Learning progress — {escape(student['name'])}</title>
<style>body{{font:16px/1.6 system-ui,sans-serif;color:#182d40;max-width:850px;margin:40px auto;padding:0 24px}}
header{{border-top:7px solid #efc44b;padding-top:20px}}h1{{font-size:2rem;margin:.4em 0}}h2{{font-size:1.2rem;margin:.3em 0}}
.meta,small{{color:#536879}}section{{border-top:1px solid #d4dee6;padding:20px 0;break-inside:avoid}}
.note{{background:#f0f4f7;padding:16px}}code{{font-size:.85em;overflow-wrap:anywhere}}
.table-wrap{{overflow-x:auto}}table{{width:100%;border-collapse:collapse;font-size:.9rem}}
th,td{{padding:12px 8px;text-align:left;vertical-align:top;border-bottom:1px solid #d4dee6}}
tbody th{{font-weight:500;width:25%}}thead{{background:#f0f4f7}}tr{{break-inside:avoid}}
@media print{{body{{margin:0;max-width:none;font-size:11pt}}header{{break-after:avoid}}
table{{font-size:9pt}}thead{{display:table-header-group}}.table-wrap{{overflow:visible}}}}
</style></head><body><header><strong>Young Innovators Australia · C101</strong>
<h1>Learning progress</h1><h2>{escape(student['name'])}</h2>
<p>Linux username: {escape(student['username'])}<br>Generated: {escape(generated)}<br>
Report timezone: {escape(timezone_name)}</p></header>
<p>Saved work is recorded for <strong>{student['core_submitted']} of {student['core_exercises']}</strong>
core exercises in this report.<br>Core exercises with passing released tests: <strong>{student['core_released_pass']}</strong>.<br>
Additional core exercises with passing public tests awaiting independent verification: <strong>{student['core_public_pass']}</strong>.</p>
<p class="note">These records describe submitted work. “No submission recorded” does not mean an
exercise was deliberately skipped. Public-test results have not been independently verified; released
results are published by staff. Dates show when submissions were received, not time spent learning.
Results reflect the tests in use at submission or marking. Practice and extension tasks are labelled;
they do not enter the core totals. Work done in Khan Academy or other activities is not captured here.
Your tutor can add context below.</p>
<div class="table-wrap"><table><thead><tr><th>Exercise</th><th>Latest result</th><th>Submission history</th>
<th>First public pass<br><small>Unverified; submission date</small></th></tr></thead><tbody>{''.join(body)}</tbody></table></div>
<section><h2>Tutor feedback</h2><p>Something you did well: __________________________________________</p>
<p>One next step: __________________________________________________</p></section>
</body></html>'''


def csv_value(value):
    text = str(value)
    # Prevent names/notes from becoming spreadsheet formulas when CSV is opened.
    return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text


def write_csv(path, rows, fields):
    with path.open("x", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        writer.writerows({key: csv_value(row.get(key, "")) for key in fields} for row in rows)


def export(snapshot, output, *, catalog=None, roster=None, through_week=None,
           student=None, timezone_name="Australia/Sydney"):
    try:
        zone = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        raise ValueError(f"Unknown timezone: {timezone_name}") from None
    records = students(snapshot, catalog, roster, through_week, student, zone)
    output = Path(output).absolute()
    if os.path.lexists(output):
        raise ValueError("Report directory already exists; choose a new output directory")
    output.parent.mkdir(parents=True, exist_ok=True)
    generated = timestamp(datetime.now(timezone.utc).isoformat(), zone)
    previous_mask = os.umask(0o077)
    try:
        with tempfile.TemporaryDirectory(dir=output.parent, prefix=".reports-") as temporary:
            draft = Path(temporary) / "reports"
            draft.mkdir(mode=0o700)
            for record in records:
                (draft / f'{record["username"]}.html').write_text(
                    html_report(record, generated, timezone_name), encoding="utf-8")
            summary_fields = ["username", "name", "core_exercises", "core_submitted", "core_released_pass",
                              "core_public_pass", "core_no_submission", "core_unavailable"]
            write_csv(draft / "summary.csv", records, summary_fields)
            exercise_rows = [dict(username=record["username"], name=record["name"], **exercise,
                                  status=LABELS[exercise["state"]])
                             for record in records for exercise in record["exercises"]]
            fields = ["username", "name", "activity", "week", "title", "kind", "status", "attempts",
                      "latest_version", "first_submitted", "latest_submitted", "first_public_pass",
                      "public_tests", "released_tests"]
            write_csv(draft / "progress.csv", exercise_rows, fields)
            selected_activities = {exercise["activity"] for record in records for exercise in record["exercises"]}
            selected_names = {record["username"]: record["name"] for record in records}
            history = [dict(username=row["username"], name=selected_names[row["username"]],
                            activity=activity, version=row["number"],
                            submitted=timestamp(row.get("submitted"), zone),
                            submitted_original=row.get("submitted") or "",
                            public_tests=result_text(public_counts(row)),
                            released_tests=result_text(released_counts(row)))
                       for activity, submissions in sorted(snapshot.items()) if activity in selected_activities
                       for row in sorted(submissions, key=lambda row: (row["username"], row["number"]))
                       if row["username"] in selected_names]
            write_csv(draft / "submissions.csv", history,
                      ["username", "name", "activity", "version", "submitted", "submitted_original",
                       "public_tests", "released_tests"])
            (draft / "snapshot.json").write_text(json.dumps(dict(generated=generated,
                timezone=timezone_name, through_week=through_week, students=records), indent=2,
                ensure_ascii=False) + "\n", encoding="utf-8")
            draft.rename(output)
    finally:
        os.umask(previous_mask)
    return len(records)
