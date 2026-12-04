# C101

C101 is a Python 3 command for fetching exercises, running autotests, and
submitting files on a Linux teaching server. Students sign in with their own
Linux accounts. The local Unix socket uses Linux credentials to identify each
caller. It stores course data as ordinary files in a private course directory.
Every Linux account, including staff, can submit without registering.

## Install on the YIA server

Use a Linux server with systemd, Python 3, and separate Linux logins for staff
and students. Formal marking also needs Bubblewrap and working unprivileged
user namespaces. On Debian or Ubuntu, install the packages with:

```sh
sudo apt install python3 bubblewrap
```

Log in to the YIA server, go to the pulled repository, and run the installer.
Replace `teacher` with an existing Linux username for the first course admin.

```sh
cd /path/to/course-submission
sudo dash install-server.sh teacher
systemctl status c101.service --no-pager
C101 test
```

The installer creates the unprivileged `c101svc` service account, installs
the command in `/usr/local/bin`, and enables the service at boot. It keeps
course files in `/var/lib/c101/C101`. You can rerun it after pulling an
update. It preserves the course folders and staff list on subsequent runs.
Existing staff can grant access with `C101 admin add USERNAME`.

Existing file-based courses, including Week 1–3 submissions, keep their
directories, metadata and timestamps when the installer is rerun. Reporting
reads the existing summary API and needs no storage conversion.

If you installed the earlier SQLite version at `/var/lib/c101/data/course.db`
and have no file-based course tree, the installer stops before changing
anything. That database needs a separate export/migration based on its actual
schema. It must not be replaced with an empty course when students have
already submitted work.

Log in as a student and run `C101 test` again. It should report the student's
Linux username. Then follow the sample activity below to check that the
student can submit and that a staff account can mark and release feedback.
If the service fails to start, inspect its log with
`sudo journalctl -u c101.service -n 50 --no-pager`.

### Try locally without installing

Run this from the repository root in one terminal and leave it running:

```sh
demo=$(mktemp -d)
./C101 admin setup --data "$demo/data" --staff "$(id -un)"
printf 'Demo socket: %s/course.sock\n' "$demo"
./C101 admin serve --data "$demo/data" --socket "$demo/course.sock"
```

In a second terminal, export `C101_SOCKET` with the printed socket path.
Run `./C101 test` from the repository or use the absolute path to `C101`
from another working directory.

## Try one activity

From the repository root, as staff:

```sh
C101 test
C101 admin create double examples/double.py
C101 admin add-test double two --stdin examples/two.in --stdout examples/two.out --run python3 double.py
C101 admin add-test double negatives --hidden --no-out --extra examples/negative.sh --run ./negative.sh
```

From a separate working directory, as a student:

```sh
C101 fetch double
# Edit double.py to print twice the input.
C101 autotest double
C101 give double double.py
C101 summary
C101 fetch-submission double
```

The example starter deliberately returns its input unchanged. A failed public
test still allows a submission and produces a receipt. Public counts in the
summary come from the student client and are advisory.

Staff can run `C101 admin remark-test double` to verify public tests against
the latest submissions. Use `C101 admin mark-submission double` to run the full
suite, including hidden tests, and publish feedback. The student can download
it with `C101 feedback double`. Each test receives one point for passing.

Formal marking needs Bubblewrap and working Linux user namespaces. It runs
with no network or home mounts and aborts if the sandbox cannot start. Test
this with a sample submission before inviting students. Public tests execute
on the student's account, so keep public test scripts staff-controlled.
Released feedback can reveal hidden test expectations. Release marks after
the submission window for an assessment has closed. The first version does
not enforce deadlines.

## Write and edit tests

Failed tests show a line diff with `-` for student output and `+` for expected
output. Missing/extra final newlines are called out explicitly. Whitespace-only
differences show spaces as `·` and tabs as `\t`. Terminal output uses red/green;
redirected output and saved feedback stay plain text. Set `NO_COLOR=1` to
disable colour in a terminal. Comparison is exact: these display aids do not
ignore spaces, line endings or other bytes.

`C101 admin add-test --help` lists the flags. Put `--run` last, followed by
the command and its arguments. Commands use argument lists. For compilation
or multiple steps, use a staff script with a shebang and supply it with
`--extra`. Repeat `--extra` to include other files your test needs. Files are
flat UTF-8 text, and extra filenames must differ from student filenames.

For C exercises using `dcc`, the test script can compile with
`dcc -Werror -fsanitize=valgrind answer.c -o answer` and then run
`./answer`. The `-Werror` option makes compiler warnings fail the test.
Valgrind mode fits the runner's address-space limit more easily than
the default AddressSanitizer mode, which reserves a large virtual address
range. Install `dcc` and its dependencies system-wide so the formal marking
sandbox can find them. Its command path includes `/usr/local/bin` and
`/usr/bin`.

Each test has 15 seconds for compilation and execution, a 512 MiB per-process
virtual address-space limit, and a 16 MiB per-file write limit. The runner
rejects stdout or stderr at 64 KiB. The address-space limit includes the
compiler or runtime overhead. It does not raise the shell's stack limit.
For large C arrays, check how much memory the dimensions need and use heap
allocation when the array would exceed the stack.

`--no-out` checks the exit status only. `--stdout` checks stdout exactly,
including trailing newlines. With `--stdout`, stderr defaults to empty and
can be set using `--stderr`. `--exit` defaults to zero. For test replacement,
use `C101 admin remove-test ACTIVITY TEST` and add the new definition with
`--index N`. The index starts at 1 and defaults to appending.

The service is intended for a small class. Requests and replies are limited
to 2 MB each, including a full activity's marking results when releasing marks.

## Course files and permissions

```text
/var/lib/c101/C101/
├── staff                        # One staff Linux username per line
└── activities/
    └── double/
        ├── starter/
        │   └── double.py
        ├── test-info            # One test name per line, in run order
        ├── autotests/
        │   └── two/
        │       ├── command.json # Arguments, hidden flag, expected exit status
        │       ├── stdin
        │       ├── stdout
        │       ├── stderr
        │       └── extra/
        ├── submissions/
        │   └── alex/
        │       └── 1/
        │           ├── submission.json
        │           └── files/
        │               └── double.py
        └── marks.json           # Created when staff release marks
```

The course directory has mode `0700` and belongs to `c101svc`. Root can
inspect it with `sudo`. Staff and students normally use `C101`, which
checks each caller's Linux username before returning private files, tests,
or marks. For a consistent backup, stop `c101.service`, copy the course
directory with permissions preserved, and start the service again.

See [NOTES.md](NOTES.md) for the transcription and decisions.

## Export student progress reports

Run as an existing course staff user after updating the installation:

```sh
C101 admin reports --catalog /path/to/comp101/labs/catalog.csv \
    --roster /private/path/roster.csv --through-week 3 \
    --output /private/path/reports-week3
```

The output directory must be new. A roster uses two columns:

```csv
username,name
alex,Alex Example
sam,Sam Example
```

With a roster, only its students are included, even if tutors have submitted
work. Students with no submissions are included too. Without a roster, all
accounts found in submission history are included, using usernames as names.
Use `--student USERNAME` for a single report, `--through-week 4` to include the
last lab, or `--timezone Australia/Sydney` to choose date display. Without a
catalog, all registered activities are included using activity IDs as titles.
Week filtering requires a catalog.

Each export contains:

- `USERNAME.html`: individual report, readable in a browser and printable to
  PDF using the browser's Print menu. Add your own tutor feedback after reviewing.
- `summary.csv`: one row per student, with core exercise counts.
- `progress.csv`: one row per student/exercise, latest results and first/latest
  submission dates, plus the first recorded passing public submission date.
- `submissions.csv`: all included submission versions and their recorded dates,
  including the original timestamp for reference.
- `snapshot.json`: the generated report records, for later processing.

Public counts come from the student client and remain unverified. Released
marks apply to their particular submission version; older marks do not verify
a later resubmission. Zero configured tests never count as passing. Tests may
have changed between submissions. Missing dates stay unknown. Dates record
submission receipt, not time spent coding or the exact time of mastery.
“No submission recorded” is deliberately different from “skipped”. Unregistered
catalog exercises are labelled separately. Practice/extension tasks do not
enter the core exercise counts.

Reports do not determine attendance, certificate eligibility or a learner's
ability. Record offline work, supported activities and personal next steps in
tutor feedback. Exporting is read-only with respect to the course tree.
Directories use mode `0700` and report files `0600`. Keep the roster and report
exports in a private directory outside the public handout site.

## Maintain the service

- [C101](C101) defines the student and staff commands and their help.
- [store.py](store.py) checks Linux identities and reads and writes course files.
- [runner.py](runner.py) stages test files and runs programs, with Bubblewrap
  for staff marking.
- [compare-output.sh](compare-output.sh) uses dash, `cmp`, `diff` and `awk` to
  explain output differences without losing trailing newlines.
- [install-server.sh](install-server.sh) installs the command and the
  [systemd unit](c101.service).

Keep course handouts, starter files and registration scripts with the course
materials. The service does not need a copy of the course website.

Python handles the Unix socket protocol, Linux account authentication,
private file storage and process limits. Dash handles output comparison and
the installer; lab registration also uses shell scripts. Retaining the
service avoids giving student processes write access to private submissions.

Run feedback regression checks with:

```sh
python3 -m unittest discover -s tests -v
```
