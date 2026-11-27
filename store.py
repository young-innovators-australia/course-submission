"""Authenticate Linux clients and store course data. Never runs submissions."""

import fcntl
import json
import os
import pwd
import re
import socket
import socketserver
import shutil
import struct
import tempfile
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


def write_text(path, contents):
    """Replace one text file atomically in its own directory."""
    with tempfile.TemporaryDirectory(dir=path.parent) as temporary:
        draft = Path(temporary) / "new"
        draft.write_bytes(contents.encode())
        draft.replace(path)


def read_json(path):
    """Read a JSON metadata file."""
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    """Save readable metadata without exposing a half-written file."""
    write_text(path, json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def text_lines(path):
    """Read a list of names, ignoring blank lines."""
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_bundle(directory, bundle):
    """Save validated filenames as ordinary UTF-8 files."""
    directory.mkdir()
    for filename, contents in files(bundle).items():
        (directory / filename).write_bytes(contents.encode())


def read_bundle(directory):
    """Read an ordinary file bundle while preserving its newline bytes."""
    return {path.name: path.read_bytes().decode() for path in sorted(directory.iterdir())}


def setup(path, staff):
    """Create the private course tree and register the first staff user."""
    name(staff)
    pwd.getpwnam(staff)
    if path.exists():
        raise FileExistsError(f"Course data already exists: {path}")
    with tempfile.TemporaryDirectory(dir=path.parent) as temporary:
        draft = Path(temporary) / "course"
        draft.mkdir(mode=0o700)
        (draft / "staff").write_text(staff + "\n", encoding="utf-8")
        (draft / "activities").mkdir()
        draft.rename(path)


def activity_path(course, activity):
    """Find an existing activity by name."""
    path = course / "activities" / name(activity)
    if not path.is_dir():
        raise ValueError(f"Unknown activity: {activity}")
    return path


def create_activity(course, activity, starter):
    """Publish a complete activity directory in one rename."""
    parent = course / "activities"
    target = parent / name(activity)
    if target.exists():
        raise ValueError(f"Activity already exists: {activity}")
    with tempfile.TemporaryDirectory(dir=parent, prefix=".new-") as temporary:
        draft = Path(temporary) / "activity"
        draft.mkdir()
        write_bundle(draft / "starter", starter)
        (draft / "autotests").mkdir()
        (draft / "submissions").mkdir()
        (draft / "test-info").touch()
        draft.rename(target)


def read_tests(activity):
    """Load autotests in the order in test-info."""
    tests = []
    for test_name in text_lines(activity / "test-info"):
        path = activity / "autotests" / name(test_name)
        test = read_json(path / "command.json")
        test["name"] = test_name
        test["extras"] = read_bundle(path / "extra")
        for field in ("stdin", "stdout", "stderr"):
            test[field] = (path / field).read_bytes().decode()
        tests.append(test)
    return tests


def save_test(activity, test, index):
    """Create the test files and insert the name into the order list."""
    validate_test(test)
    order_file = activity / "test-info"
    order = text_lines(order_file)
    test_name = test["name"]
    if test_name in order:
        raise ValueError("A test with that name already exists")
    if index is None:
        index = len(order) + 1
    if type(index) is not int or not 1 <= index <= len(order) + 1:
        raise ValueError(f"Index must be between 1 and {len(order) + 1}")
    parent = activity / "autotests"
    target = parent / test_name
    if target.exists():
        # An interrupted add or remove can leave a directory outside test-info.
        shutil.rmtree(target)
    with tempfile.TemporaryDirectory(dir=parent) as temporary:
        draft = Path(temporary) / "test"
        draft.mkdir()
        metadata = {key: test[key] for key in ("command", "hidden", "no_out", "exit")}
        write_json(draft / "command.json", metadata)
        write_bundle(draft / "extra", test["extras"])
        for field in ("stdin", "stdout", "stderr"):
            (draft / field).write_bytes(test[field].encode())
        draft.rename(target)
    order.insert(index - 1, test_name)
    write_text(order_file, "".join(test_name + "\n" for test_name in order))


def remove_test(activity, test_name):
    """Remove a test from the order list and delete its files."""
    name(test_name)
    order_file = activity / "test-info"
    order = text_lines(order_file)
    if test_name not in order:
        raise ValueError("No test with that name")
    order.remove(test_name)
    write_text(order_file, "".join(item + "\n" for item in order))
    shutil.rmtree(activity / "autotests" / test_name)


def versions(directory):
    """Return the published numeric submission directories in order."""
    if not directory.is_dir():
        return []
    return sorted(int(path.name) for path in directory.iterdir()
                  if path.is_dir() and path.name.isascii() and path.name.isdecimal())


def read_marks(activity):
    """Read the activity's released marks, or an empty mapping before marking."""
    path = activity / "marks.json"
    return read_json(path) if path.is_file() else {}


def submissions(activity, username=None):
    """List submission records, optionally for just the caller's account."""
    directory = activity / "submissions"
    marks = read_marks(activity)
    users = [directory / name(username)] if username is not None else sorted(directory.iterdir())
    rows = []
    for user in users:
        for number in versions(user):
            metadata = read_json(user / str(number) / "submission.json")
            mark = marks.get(user.name, {}).get(str(number))
            rows.append(dict(activity=activity.name, username=user.name, number=number,
                             mark=mark, **metadata))
    return rows


def submission_path(activity, username, number=None):
    """Find a numbered submission, defaulting to the latest version."""
    directory = activity / "submissions" / name(username)
    if number is None:
        number = max(versions(directory), default=0)
    if type(number) is not int or number < 1 or not (directory / str(number)).is_dir():
        raise ValueError(f"No matching submission for {username}")
    return directory / str(number)


def get_submission(activity, username, number):
    """Read the source files from one published submission."""
    path = submission_path(activity, username, number)
    return dict(number=int(path.name), files=read_bundle(path / "files"))


def save_submission(activity, username, bundle, public):
    """Assign the next submission number and publish the files atomically."""
    files(bundle)
    if not bundle:
        raise ValueError("At least one file is required")
    if not isinstance(public, list) or len(public) != 2 or not all(
        type(count) is int and 0 <= count <= 1000 for count in public
    ) or public[0] > public[1]:
        raise ValueError("Invalid public test counts")
    directory = activity / "submissions" / name(username)
    directory.mkdir(exist_ok=True)
    number = max(versions(directory), default=0) + 1
    with tempfile.TemporaryDirectory(dir=directory) as temporary:
        draft = Path(temporary) / "submission"
        draft.mkdir()
        write_bundle(draft / "files", bundle)
        date = datetime.now(timezone.utc).isoformat(timespec="seconds")
        write_json(draft / "submission.json", dict(submitted=date, public=public))
        draft.rename(directory / str(number))
    return number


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


def staff_action(course, request):
    """Dispatch administrative requests after the caller's staff check."""
    action = request["action"]
    if action == "add":
        username = name(request["username"])
        pwd.getpwnam(username)
        staff_file = course / "staff"
        staff = text_lines(staff_file)
        if username not in staff:
            write_text(staff_file, "\n".join([*staff, username]) + "\n")
        return None
    if action == "summary":
        return {activity.name: submissions(activity)
                for activity in sorted((course / "activities").iterdir()) if activity.is_dir()
                and NAME.fullmatch(activity.name)}
    if action == "create":
        create_activity(course, request["activity"], request["starter"])
        return None
    activity = activity_path(course, request["activity"])
    if action == "activity-summary":
        return submissions(activity)
    if action == "fetch-submission":
        return get_submission(activity, request["username"], request.get("number"))
    if action == "add-test":
        save_test(activity, request["test"], request.get("index"))
    elif action == "remove-test":
        remove_test(activity, request["test_name"])
    elif action == "mark-input":
        latest = {path.name: max(versions(path), default=0)
                  for path in sorted((activity / "submissions").iterdir())}
        return dict(tests=read_tests(activity),
                    latest={user: number for user, number in latest.items() if number})
    elif action == "release":
        if request["tests"] != read_tests(activity):
            raise ValueError("Tests changed during marking. Run marking again.")
        marks = read_marks(activity)
        for report in request["reports"]:
            username = name(report["username"])
            path = submission_path(activity, username, report["number"])
            marks.setdefault(username, {})[path.name] = report["results"]
        write_json(activity / "marks.json", marks)
    else:
        raise ValueError("Unknown staff command")
    return None


def dispatch(course, username, request):
    """Handle a request using the identity authenticated by the Linux socket."""
    action = request["action"]
    if action == "ping":
        return username
    if request.get("admin"):
        if username not in text_lines(course / "staff"):
            raise ValueError("This command requires course staff access")
        return staff_action(course, request)
    if action == "summary":
        return [row for activity in sorted((course / "activities").iterdir())
                if activity.is_dir() and NAME.fullmatch(activity.name)
                for row in submissions(activity, username)]
    activity = activity_path(course, request["activity"])
    if action == "fetch":
        return read_bundle(activity / "starter")
    if action == "autotest":
        return [test for test in read_tests(activity) if not test["hidden"]]
    if action == "fetch-submission":
        return get_submission(activity, username, request.get("number"))
    if action == "give":
        return save_submission(activity, username, request["files"], request["public"])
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
            result = dispatch(self.server.course, pwd.getpwuid(uid).pw_name, request)
            write_message(self.wfile, {"result": result})
        except (ValueError, OSError, KeyError, TypeError) as error:
            try:
                write_message(self.wfile, {"error": str(error)})
            except OSError:
                pass


def serve(path, socket_path):
    """Serve requests serially, with one service allowed per course tree."""
    if not (path / "staff").is_file() or not (path / "activities").is_dir():
        raise ValueError("Run admin setup first")
    with (path / ".service-lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("A service is already running for this course") from None
        with socketserver.UnixStreamServer(str(socket_path), Handler) as server:
            server.course = path
            socket_path.chmod(0o666)
            try:
                server.serve_forever()
            finally:
                socket_path.unlink()
