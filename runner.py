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
            actual_lines = actual.splitlines(keepends=True)
            expected_lines = expected.splitlines(keepends=True)
            for i in range(max(len(actual_lines), len(expected_lines))):
                got = actual_lines[i] if i < len(actual_lines) else None
                want = expected_lines[i] if i < len(expected_lines) else None
                if got != want:
                    show = lambda line: "<end of output>" if line is None else repr(line[:240].decode(errors="backslashreplace"))
                    errors.append(f"{label}, line {i + 1}: expected {show(want)}, got {show(got)}")
                    break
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


def report(results):
    """Format test outcomes for terminals and released feedback files."""
    lines = []
    for result in results:
        status = "PASS" if result["passed"] else "FAIL"
        lines.append(f"{status} {result['name']}")
        lines.extend(f"  {error}" for error in result["errors"])
    lines.append(f"{sum(result['passed'] for result in results)}/{len(results)} passed")
    return "\n".join(lines)
