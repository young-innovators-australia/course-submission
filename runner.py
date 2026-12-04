"""Run public tests locally and formal tests inside Bubblewrap."""

import os
import resource
import shutil
import signal
import subprocess
import tempfile
from pathlib import Path

OUTPUT_LIMIT = 65_536
FILE_LIMIT = 16 * 1024**2
MEMORY_LIMIT = 512 * 1024**2
WORKSPACE_LIMIT = 64 * 1024**2
TIME_LIMIT = 15


def set_resource_limits():
    """Cap files and address space, and disable core dumps in the child process."""
    resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_LIMIT, FILE_LIMIT))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT, MEMORY_LIMIT))


def sandbox_command(command, directory):
    """Build an isolated command with no network or host home directories."""
    bwrap = shutil.which("bwrap")
    if not bwrap:
        raise ValueError("Formal marking requires Bubblewrap (bwrap)")
    args = [bwrap, "--unshare-all", "--die-with-parent", "--cap-drop", "ALL",
            "--ro-bind", "/usr", "/usr", "--dev", "/dev", "--proc", "/proc",
            "--size", str(WORKSPACE_LIMIT), "--tmpfs", "/tmp",
            "--size", str(WORKSPACE_LIMIT), "--tmpfs", "/work",
            "--ro-bind", str(directory), "/input", "--chdir", "/work"]
    for system_path in ("/bin", "/sbin", "/lib", "/lib64", "/lib32"):
        path = Path(system_path)
        if path.is_symlink() and Path("/usr") in path.resolve().parents:
            args += ["--symlink", os.readlink(path), system_path]
        elif path.exists():
            args += ["--ro-bind", system_path, system_path]
    return [*args, "--", "/bin/sh", "-c", 'cp -a /input/. . && exec "$@"', "runner", *command]


def check_sandbox():
    """Verify isolation is available before attempting formal marking."""
    with tempfile.TemporaryDirectory() as directory:
        command = sandbox_command(["/bin/true"], Path(directory))
        result = subprocess.run(command, capture_output=True, timeout=TIME_LIMIT)
    if result.returncode:
        raise ValueError("Bubblewrap could not start: " + result.stderr.decode(errors="replace").strip())


def execute(command, stdin, cwd):
    """Capture bounded output, with a time limit for the process group."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        with subprocess.Popen(
            command, cwd=cwd, stdin=subprocess.PIPE, stdout=out, stderr=err,
            start_new_session=True, preexec_fn=set_resource_limits,
            env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/nonexistent",
                 "LC_ALL": "C.UTF-8"},
        ) as process:
            try:
                process.communicate(stdin.encode(), timeout=TIME_LIMIT)
            except subprocess.TimeoutExpired:
                raise ValueError(f"Timed out after {TIME_LIMIT} seconds") from None
            finally:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            out.seek(0)
            err.seek(0)
            return process.returncode, out.read(OUTPUT_LIMIT), err.read(OUTPUT_LIMIT)


def compare(test, status, stdout, stderr):
    """Return short diagnostics for unexpected exit status or output."""
    errors = []
    if status != test["exit"]:
        errors.append(f"Exit status: expected {test['exit']}, got {status}")
    if test["no_out"]:
        if errors and stderr:
            errors.append(f"Stderr: {stderr[:500].decode(errors='backslashreplace')!r}")
        return errors
    for label, actual in (("stdout", stdout), ("stderr", stderr)):
        expected = test[label].encode()
        if actual != expected:
            with tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                (directory / "actual").write_bytes(actual)
                (directory / "expected").write_bytes(expected)
                result = subprocess.run(
                    ["/bin/dash", str(Path(__file__).with_name("compare-output.sh")),
                     label, str(directory / "actual"), str(directory / "expected")],
                    capture_output=True, timeout=5,
                )
                if result.returncode != 1:
                    raise ValueError("Output comparison failed: " + result.stderr.decode(errors="replace"))
                if actual + b"\n" == expected:
                    errors.append(f"Missing newline at the end of {label}.")
                elif expected + b"\n" == actual:
                    errors.append(f"Extra newline at the end of {label}.")
                # Show control bytes safely; student output must not control the terminal.
                explanation = result.stdout.decode(errors="backslashreplace")
                explanation = "".join(c if c in "\n\t" or c.isprintable()
                                      else f"\\x{ord(c):02x}" for c in explanation)
                errors.append(explanation.rstrip("\n"))
    return errors


def run_test(test, sources, formal=False):
    """Stage submission and extra files, then run one test in a fresh directory."""
    from store import files

    try:
        files(sources)
        files(test["extras"])
        if sources.keys() & test["extras"].keys():
            raise ValueError("Submitted file has the same name as a test extra")
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            for filename, contents in sources.items():
                (directory / filename).write_bytes(contents.encode())
            for filename, contents in test["extras"].items():
                path = directory / filename
                path.write_bytes(contents.encode())
                if contents.startswith("#!"):
                    path.chmod(0o700)
            command = test["command"]
            if formal:
                command = sandbox_command(command, directory)
            status, stdout, stderr = execute(command, test["stdin"], directory)
            if len(stdout) >= OUTPUT_LIMIT or len(stderr) >= OUTPUT_LIMIT:
                raise ValueError("Output limit reached")
            errors = compare(test, status, stdout, stderr)
    except (OSError, ValueError) as error:
        errors = [str(error)]
    return dict(name=test["name"], passed=not errors, errors=errors)


def report(results, color=False):
    """Format test outcomes for terminals and released feedback files."""
    lines = []
    def paint(text, code):
        return f"\033[{code}m{text}\033[0m" if color else text

    for result in results:
        status = "passed" if result["passed"] else "failed"
        lines.append(paint(f"Test {result['name']} - {status}", "32" if result["passed"] else "31"))
        for error in result["errors"]:
            for line in error.splitlines():
                if line.startswith(("-", "+")):
                    line = paint(line, "31" if line.startswith("-") else "32")
                lines.append(f"  {line}")
    passed = sum(result["passed"] for result in results)
    lines.append(f"** {passed} tests passed, {len(results) - passed} tests failed **")
    return "\n".join(lines)
