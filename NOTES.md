# Transcription of the handwritten specification

This is a best-effort reading of the two supplied photographs. Square brackets
mark uncertain text. Crossed-out passages have not been treated as requirements.

## Page 1

- Directory: `C101` (arrow labelled “directory”).
- `staff`: file with usernames of all authorised staff. Only these people may
  use `admin`.
- Activity directories: `activity-name`, multiple activities.
- Within an activity: `submissions`, `autotests` and `test-info`. The apparent
  fourth item was crossed out, as the author confirmed.
- Tests: `autotest-name`, input/commands and output. Includes compiling, any
  CLI arguments, and a return value. The author clarified that `-no_out` is
  for custom test scripts that report pass/fail through their exit status.
- Hidden tests and other flags such as [“int”, “str”?] (lower priority).
- Note: when running a test command, a nonzero exit normally means failure.
  Output comparison is optional for custom tests.
- Notes mention ordering tests and empty lines being skipped.
- `C101 test`: check whether people can access it [meaning unclear].
- `C101 admin setup`: sets everything up initially if not already set up.
  First user to run it is staff/admin; `C101 admin add <username>`.

## Page 2

- Student commands: `C101 fetch <activity>` (starter/given files; a note points
  to an “autotests directory”); `C101 autotest <activity>`;
  `C101 give <activity> <file1 ... fileN>` (space-separated files).
- Give runs autotest and stores submissions [a crossed-out phrase follows].
- `C101 help`: lists all student commands (`fetch`, `autotest`, `give`, [possibly
  `test` and `index` — uncertain]).
- Staff can also use student functions.
- `C101 admin add-test <activity> <test-name> <stdin> <output-files>`
  [argument names and order unclear, with several edits]. A “no-out” option
  means no output comparison. Extra files may be staged alongside the source.
  Hidden flag mentioned; make a submissions directory [uncertain attachment].
- `C101 admin create <activity>` creates all directories.
- `C101 admin fetch-submission <activity> <student-username>
  <submission-number>`: save output in current directory.
- `C101 admin activity-summary <activity>` lists all students who submitted,
  submission counts and number of passes [placement of last phrase uncertain].
- `C101 admin summary`: lists all activities, number of students who submitted,
  number of passes.
- `C101 admin test <activity> <test-name>` [“remove” written above “test”].
- `C101 admin remark-test <activity>`: rerun all autotests.
- `C101 admin mark-submission <activity>`: unclear note underneath about work.

## Ambiguities and first-version decisions

1. `fetch` downloads starter files; staff `fetch-submission` retrieves submitted
   files. This deliberately differs from Turnip's use of `fetch`.
2. Nonzero exit versus “return value”: support an explicitly expected exit code,
   default zero. Compare stdout, stderr and exit code exactly, including newlines.
3. Choose `--stdout FILE` to compare output or `--no-out` to check exit status
   only. An empty output file means the program should print nothing. There is
   no reference implementation requirement.
4. Test ordering follows the `test-info` text file, one test name per line. `--index` is 1-based and
   defaults to appending. Remove and reinsert a test to replace it.
5. `give` runs public tests, then stores files even on test failure; its receipt
   does not imply a pass. Hidden tests run only during staff marking.
6. Use uppercase `C101` and one configured course with separate Linux accounts.
   Course provisioning and the course website are future components.
7. `C101 test` checks service access. `remark-test` checks public tests against
   the latest submissions. `mark-submission` runs public and hidden tests and
   releases the results once the run finishes.
8. Keep all submission versions. Students can retrieve their own versions and
   download feedback for released marks. Summaries display `?` before marking.
9. The initial guess that the crossed-out word meant a reference implementation
   came from the transcription, rather than a requirement in the notes.

## References consulted

- https://cgi.cse.unsw.edu.au/~cs2041/26T1/assignments/ass1/index.html
- https://github.com/COMP1511UNSW/autotest

These informed behaviour; this project does not copy their implementation.
