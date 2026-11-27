"""Authenticate Linux clients and store course data. Never runs submissions."""

import json
import os
import pwd
import re
import socket
import socketserver
import sqlite3
import struct
from datetime import datetime, timezone
from pathlib import Path

LIMIT = 2_000_000
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,79}")


def name(value):
    """Validate a single activity, test, username, or file name."""
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise ValueError(f"Invalid name: {value!r}")
    return value


def files(value):
    """Validate a bundle of flat UTF-8 files."""
    if not isinstance(value, dict):
        raise ValueError("Expected a file bundle")
    for filename, contents in value.items():
        name(filename)
        if not isinstance(contents, str):
            raise ValueError("Files must contain UTF-8 text")
    return value


def read_message(stream):
    """Read one bounded JSON message from a stream."""
    data = stream.readline(LIMIT + 1)
    if not data.endswith(b"\n") or len(data) > LIMIT:
        raise ValueError("Incomplete or oversized message")
    return json.loads(data)


def write_message(stream, payload):
    """Send one bounded JSON message."""
    data = json.dumps(payload, ensure_ascii=False).encode() + b"\n"
    if len(data) > LIMIT:
        raise ValueError("Message exceeds the 2 MB limit")
    stream.write(data)
    stream.flush()


def setup(path, staff):
    """Create a private database and grant the initial staff account access."""
    pwd.getpwnam(staff)
    path.mkdir(mode=0o700)
    with sqlite3.connect(path / "course.db") as db:
        db.executescript("""
            CREATE TABLE staff (username TEXT PRIMARY KEY);
            CREATE TABLE activity (name TEXT PRIMARY KEY, starter TEXT, tests TEXT);
            CREATE TABLE submission (
                activity TEXT, username TEXT, number INTEGER, submitted TEXT,
                files TEXT, public TEXT, mark TEXT, PRIMARY KEY (activity, username, number)
            );
        """)
        db.execute("INSERT INTO staff VALUES (?)", (staff,))


def get_activity(db, activity):
    """Read the starter files and ordered tests for one activity."""
    row = db.execute("SELECT starter, tests FROM activity WHERE name = ?", (activity,)).fetchone()
    if row is None:
        raise ValueError(f"Unknown activity: {activity}")
    return tuple(json.loads(value) for value in row)


def submissions(db, activity=None, username=None):
    """Read submission metadata for the given activity and user, if specified."""
    rows = db.execute("""
        SELECT activity, username, number, submitted, public, mark FROM submission
        WHERE (? IS NULL OR activity = ?) AND (? IS NULL OR username = ?)
        ORDER BY activity, username, number
    """, (activity, activity, username, username))
    return [dict(activity=a, username=u, number=n, submitted=d,
                 public=json.loads(p), mark=json.loads(m))
            for a, u, n, d, p, m in rows]


def get_submission(db, activity, username, number):
    """Retrieve a numbered submission, or the latest if number is absent."""
    row = db.execute("""
        SELECT number, files FROM submission WHERE activity = ? AND username = ?
        AND (? IS NULL OR number = ?) ORDER BY number DESC LIMIT 1
    """, (activity, username, number, number)).fetchone()
    if row is None:
        raise ValueError(f"No matching submission for {username}")
    return dict(number=row[0], files=json.loads(row[1]))


def validate_test(test):
    """Check the fields stored by add-test before accepting a test."""
    name(test["name"])
    command = test["command"]
    if not isinstance(command, list) or not command or not all(
        isinstance(arg, str) and "\0" not in arg for arg in command
    ):
        raise ValueError("Supply a command and its arguments")
    if not command[0]:
        raise ValueError("Command cannot be empty")
    files(test["extras"])
    for key in ("stdin", "stdout", "stderr"):
        if not isinstance(test[key], str):
            raise ValueError(f"{key} must be text")
    for key in ("hidden", "no_out"):
        if type(test[key]) is not bool:
            raise ValueError(f"{key} must be a boolean")
    if type(test["exit"]) is not int or not 0 <= test["exit"] <= 255:
        raise ValueError("Expected exit status must be between 0 and 255")


def staff_action(db, request):
    """Dispatch administrative requests after the caller's staff check."""
    action = request["action"]
    if action == "add":
        username = name(request["username"])
        pwd.getpwnam(username)
        db.execute("INSERT OR IGNORE INTO staff VALUES (?)", (username,))
        return None
    if action == "summary":
        activities = [row[0] for row in db.execute("SELECT name FROM activity ORDER BY name")]
        return {activity: submissions(db, activity) for activity in activities}
    activity = name(request["activity"])
    if action == "create":
        db.execute("INSERT INTO activity VALUES (?, ?, '[]')",
                   (activity, json.dumps(files(request["starter"]))))
        return None
    _, tests = get_activity(db, activity)
    if action == "activity-summary":
        return submissions(db, activity)
    if action == "fetch-submission":
        return get_submission(db, activity, name(request["username"]), request.get("number"))
    if action == "add-test":
        test = request["test"]
        validate_test(test)
        if any(item["name"] == test["name"] for item in tests):
            raise ValueError("A test with that name already exists")
        index = request.get("index")
        if index is None:
            index = len(tests) + 1
        if type(index) is not int or not 1 <= index <= len(tests) + 1:
            raise ValueError(f"Index must be between 1 and {len(tests) + 1}")
        tests.insert(index - 1, test)
    elif action == "remove-test":
        remaining = [test for test in tests if test["name"] != request["test_name"]]
        if len(remaining) == len(tests):
            raise ValueError("No test with that name")
        tests = remaining
    elif action == "mark-input":
        latest = {row["username"]: row["number"] for row in submissions(db, activity)}
        return dict(tests=tests, latest=latest)
    elif action == "release":
        if request["tests"] != tests:
            raise ValueError("Tests changed during marking. Run marking again.")
        for report in request["reports"]:
            target = (activity, name(report["username"]), report["number"])
            changed = db.execute("""
                UPDATE submission SET mark = ?
                WHERE activity = ? AND username = ? AND number = ?
            """, (json.dumps(report["results"]), *target))
            if changed.rowcount != 1:
                raise ValueError("Submission disappeared during marking")
        return None
    else:
        raise ValueError("Unknown staff command")
    db.execute("UPDATE activity SET tests = ? WHERE name = ?", (json.dumps(tests), activity))
    return None


def dispatch(db, username, request):
    """Handle a request using the identity authenticated by the Linux socket."""
    action = request["action"]
    if action == "ping":
        return username
    if request.get("admin"):
        if db.execute("SELECT 1 FROM staff WHERE username = ?", (username,)).fetchone() is None:
            raise ValueError("This command requires course staff access")
        return staff_action(db, request)
    if action == "summary":
        return submissions(db, username=username)
    activity = name(request["activity"])
    starter, tests = get_activity(db, activity)
    if action == "fetch":
        return starter
    if action == "autotest":
        return [test for test in tests if not test["hidden"]]
    if action == "fetch-submission":
        return get_submission(db, activity, username, request.get("number"))
    if action == "give":
        bundle = files(request["files"])
        if not bundle:
            raise ValueError("At least one file is required")
        number = db.execute("""
            SELECT COALESCE(MAX(number), 0) + 1 FROM submission
            WHERE activity = ? AND username = ?
        """, (activity, username)).fetchone()[0]
        date = datetime.now(timezone.utc).isoformat(timespec="seconds")
        public = request["public"]
        if not isinstance(public, list) or len(public) != 2 or not all(
            type(count) is int and 0 <= count <= 1000 for count in public
        ) or public[0] > public[1]:
            raise ValueError("Invalid public test counts")
        db.execute("INSERT INTO submission VALUES (?, ?, ?, ?, ?, ?, 'null')",
                   (activity, username, number, date, json.dumps(bundle), json.dumps(public)))
        return number
    raise ValueError("Unknown command")


class Handler(socketserver.StreamRequestHandler):
    """Serve one authenticated request over the course socket."""

    def handle(self):
        """Get peer credentials, process the request, and send its result."""
        self.request.settimeout(3)
        try:
            credentials = self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
            _, uid, _ = struct.unpack("3i", credentials)
            request = read_message(self.rfile)
            if not isinstance(request, dict):
                raise ValueError("Expected a request object")
            with sqlite3.connect(self.server.database) as db:
                db.execute("BEGIN IMMEDIATE")
                result = dispatch(db, pwd.getpwuid(uid).pw_name, request)
            write_message(self.wfile, {"result": result})
        except (ValueError, OSError, KeyError, TypeError, sqlite3.Error) as error:
            try:
                write_message(self.wfile, {"error": str(error)})
            except OSError:
                pass


def serve(path, socket_path):
    """Run the service using a socket in a directory owned by the service user."""
    database = path / "course.db"
    if not database.is_file():
        raise ValueError("Run admin setup first")
    with socketserver.UnixStreamServer(str(socket_path), Handler) as server:
        server.database = database
        socket_path.chmod(0o666)
        try:
            server.serve_forever()
        finally:
            socket_path.unlink()
