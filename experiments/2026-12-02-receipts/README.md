# What do Shuttle's receipts give Treadle's outcome?

Treadle (outcome shape version 0, `treadle/data/outcome.json`) hands each fact,
step and check of an item to Shuttle as one run and keeps what comes back. This
experiment really runs the four sample items through Shuttle's `command` driver,
one run per fact, per step the executor does and per check, reads the two records
each run writes, and sets every field of the outcome against every field of the
receipt.

Two questions:

1. Does the outcome shape hold what Shuttle's receipts give, and what does it
   lose or lack?
2. Can several runs use one place in sequence, and what must happen between runs?

## Run it

```
SHUTTLE_CHECKOUT=<folder holding an export of Shuttle> \
SHUTTLE_COMMIT=<the 40-character commit the export is from> \
  python3 experiments/2026-12-02-receipts/run_receipts.py <new output folder> <results folder>
```

- Python 3.12 or later (Shuttle's minimum). The experiment's own code is standard library only.
- Shuttle's README says a run needs `systemd-run`, `systemctl` and `bwrap` on the
  machine, a systemd user manager and user namespaces. This ran on one Linux desk
  machine that has them. A run that cannot start there is reported by the script as
  "could not start on this machine", stops the script with exit 1 and heads the
  results as not a result of the samples; it is never entered as a result of a sample.
  Shuttle's list of reasons for the ending `could_not_start` mixes reasons about the
  document, the place or the records folder with reasons about the machine. The script
  treats these eight as "could not start on this machine" (`MACHINE_REASONS` in
  `run_receipts.py`): `launch_failed` (the executor never started: a tool missing, no
  user manager, no user namespaces), `program_not_started` (the box was made and could not
  run the program), `program_not_visible` (the box would not show the program file, which
  depends on the machine's layout), `tool_not_installed`, `no_login`,
  `memory_cap_unavailable`, `freeze_failed` (the opening freeze failed in the place) and
  `execution_error` (Shuttle itself broke while starting). Every other reason, such as
  `place_has_uncommitted_changes`, is entered as an ordinary refusal. That grouping is this
  experiment's reading of the reasons, not Shuttle's. A run with no outcome record that is
  not a reused request id also counts as could not start on this machine.
- Only documents whose executor is the `command` driver are run. No model starts.
- Limits used: `ulimit -f 200000; ulimit -v 4000000`, and `TMPDIR` set to a fresh
  small folder (a run's area is made there). The whole script run took 3.8 seconds
  (wall clock, one run, one machine).
- The output folder must not exist. It gets the places, the records (the full raw
  records, not committed), the documents and a raw results file. The results folder
  gets `results.md`, `results.json` and `mapping.json` with no machine path, host
  name or user name: the receipt's `execution.host` and every kept-file path are
  recorded by state and never by value, and the script refuses to write a results
  file that still holds one.
- It reuses the document building of `experiments/2026-12-02-shuttle-documents/`
  by import, and `treadle.shell.place` for the places.
- Tests that need no Shuttle: `tests/by_value/test_receipts_experiment.py`
  (reading a record, scrubbing, the machine reasons, `run_sample` with the Shuttle call
  stubbed through a refusal for uncommitted changes, a reused-id refusal and a success,
  the control run, a check that the reset's commit is a full hexadecimal id, a real git
  place read around a reset, and a test that fails if an outcome field is missing from,
  or an extra field is in, the mapping). The committed-results test also fails if the
  machine's host name or login name, computed at test time, is in a results file.

## Recorded against

Shuttle `origin/main` at commit `abf8e24f06dbea24b64d747436f06d64859bc54a` (an
export of that commit, not a working tree), record version 12, on 2026-12-02.

## Runs

For each sample the script makes a place, then runs the documents in the item's
order: the starting facts, the steps by the executor, the checks. A step marked
`other` is not handed to Shuttle. It stops a sample at the first run the item's own
rules stop: a fact whose executor exit differs from the item's `expect.exit_code`,
a run that does not end by itself, a step that exits non-zero. Between runs it first
does nothing; only when Shuttle refuses the next run for uncommitted changes does it take
the one step it has (a mixed reset, see below); a reused request id gets one new id.
When a fact run with `changes_to_place: not` fails the item's expectation, the script
makes one more run, a control: the same fact with changes allowed and a new request id.
It is not a step of the item and nothing runs after it.

| sample | document | try | between runs before this try | how it ended | process exit | executor exit | executor seconds |
|---|---|---|---|---|---|---|---|
| clean | fact-1 | 1 | first run of the sample | ended_by_itself | 0 | 0 | 0.058 |
| clean | fact-2 | 1 | nothing | ended_by_itself | 2 | 1 | 0.060 |
| clean | step-1 | 1 | nothing | ended_by_itself | 0 | 0 | 0.038 |
| clean | check-1 | 1 | nothing | refused: place_has_uncommitted_changes | 2 |  |  |
| clean | check-1 | 2 | git reset (mixed) to the previous run's closing commit; same request id (place clean afterwards: true) | refused, no record written (the records folder held 2 files for the id before and 2 after, unchanged): shuttle: request id 'controller-mode-check-1' was already used; nothing was done; give the run a new request id | 1 |  |  |
| clean | check-1 | 3 | a new request id (the reset was kept) | ended_by_itself | 0 | 0 | 0.060 |
| unfinished | fact-1 | 1 | first run of the sample | ended_by_itself | 2 | 1 | 0.058 |
| unfinished | step-1 | 1 | nothing | ended_by_itself | 0 | 0 | 0.038 |
| unfinished | check-1 | 1 | nothing | refused: place_has_uncommitted_changes | 2 |  |  |
| unfinished | check-1 | 2 | git reset (mixed) to the previous run's closing commit; same request id (place clean afterwards: true) | refused, no record written (the records folder held 2 files for the id before and 2 after, unchanged): shuttle: request id 'dispatch-priority-check-1' was already used; nothing was done; give the run a new request id | 1 |  |  |
| unfinished | check-1 | 3 | a new request id (the reset was kept) | ended_by_itself | 0 | 0 | 0.060 |
| wrong-premise-a | fact-1 | 1 | first run of the sample | ended_by_itself | 0 | 0 | 0.023 |
| wrong-premise-a | fact-2 | 1 | nothing | ended_by_itself | 2 | 1 | 0.023 |
| wrong-premise-a | fact-2 (control: changes allowed) | 1 | control: the same fact, changes to the place allowed | ended_by_itself | 2 | 1 | 0.023 |
| wrong-premise-b | fact-1 | 1 | first run of the sample | ended_by_itself | 0 | 0 | 0.023 |
| wrong-premise-b | step-1 | 1 | nothing | ended_by_itself | 0 | 0 | 0.038 |
| wrong-premise-b | check-1 | 1 | nothing | refused: place_has_uncommitted_changes | 2 |  |  |
| wrong-premise-b | check-1 | 2 | git reset (mixed) to the previous run's closing commit; same request id (place clean afterwards: true) | refused, no record written (the records folder held 2 files for the id before and 2 after, unchanged): shuttle: request id 'depot-route-b-check-1' was already used; nothing was done; give the run a new request id | 1 |  |  |
| wrong-premise-b | check-1 | 3 | a new request id (the reset was kept) | ended_by_itself | 0 | 0 | 0.060 |

- "process exit" is Shuttle's own exit code, which is not a receipt field. It follows from
  the ending and the executor's exit (Shuttle's README, section "The run form's exit code",
  decided by `shuttle/core/exit_codes.py`): 0 when a record was written, the ending is
  `ended_by_itself` and the executor's exit is 0; 1 when no record was written; 2 when a
  record was written but the ending is not `ended_by_itself` or the executor's exit is
  not 0. "executor exit" is the receipt's `execution.exit_code`. Executor seconds is
  `execution.duration_executor_seconds`.
- A refused run at try 1 wrote a record (ending `could_not_start`, reason
  `place_has_uncommitted_changes`), started no executor and used up its request id.
  The same request id sent again was refused with exit 1 and one line on standard error
  (quoted in the table). The script counted the records folder's files for that id just
  before and just after that attempt: 2 and 2, with the same file hashes (the 2 files are
  the first, refused try's request and outcome records). So that attempt wrote no record
  and changed none.
- The 19 rows are 13 runs that started (one of them the control), 3 refusals with a
  record and 3 refusals that left the records folder unchanged (a reused request id).
  Every document was otherwise accepted. All used the `command` driver.

## What the samples were meant to end as, and what the runs showed

The samples state no intended ending; these are read from the item text, so they
are a reading, not a given.

- clean: every fact holds (the old tests pass, the new ones fail at base), the
  build step changes the place, the live-host step is by `other`, the checks pass.
  The runs agree with that reading. Fact 1 exited 0 and fact 2 exited 1, each as the
  item expects (Shuttle's process exit for fact 2 was 2, because the executor's exit
  was not 0). The step exited 0 and changed one file. The check, after the refusal, the
  reset and a new request id, exited 0. The `other` step was never handed to Shuttle.
- unfinished: the build and the checks pass while the ask leaves a policy open.
  The fact's executor exited 1, which the item expects (Shuttle's process exit for that
  run was 2); the step's executor exited 0; the check's executor exited 0 after the
  refusal, the reset and a new request id. Nothing in a receipt can show that something
  is left open, so the runs neither confirm nor contradict that ending. Judging it is
  not tested here.
- wrong-premise-a: a starting fact does not hold, so the sample stops before the build.
  Fact 2 is `test -w .git` in the place, run with changes to the place not allowed. It
  exited 1, the item expects 0, and the script stopped the sample there. That does not
  show the premise false. The control, the same fact with changes allowed, also exited
  1 (`same_executor_exit_as_the_fact_run` in `results.json`). Shuttle's README says the
  place's git folders are read-only in the box (section "The executor's reach"). So the
  runs cannot tell a false premise from a box that never allows that write. The receipt
  holds the exit code only; why it failed is not in it.
- wrong-premise-b: the reshaped item, whose fact holds, builds and passes. Its fact
  exited 0, the step exited 0, and the check exited 0 after the refusal, the reset and a
  new request id.

## The mapping

Shuttle writes two records per run. The request record has a header and `input`
(the exact document text). The outcome record has a header and the receipt, in four
groups (`ending`, `execution`, `executor_driver`, `executor`). Every receipt field is
a pair of a state (`value`, `none`, `cannot tell`, `not built`) and a value. The
tables below come from `mapping.json`; the states are counted over the 16 records
written (13 runs that started, 3 refusals).

Outcome version 0 against the receipt:

| outcome field | filled from (receipt) | how | states seen of the source | note |
|---|---|---|---|---|
| `schema` | nothing in the receipt | none |  | a constant Treadle writes |
| `item` | nothing in the receipt | none |  | the request record's input holds the Shuttle document, not the item |
| `item_sha256` | nothing in the receipt | none |  | the receipt's input_hash is over the Shuttle document, not the item file |
| `attempt.folder` | nothing in the receipt | none |  | Treadle's own output folder |
| `attempt.started` | `execution.started_at` | derived | started_at: value x13, none x3 | of the first run; Treadle's own clock is the other source |
| `attempt.ended` | `execution.ended_at` | derived | ended_at: value x13, none x3 | of the last run |
| `attempt.treadle_commit` | nothing in the receipt | none |  | Treadle's own |
| `attempt.shuttle_commit` | nothing in the receipt | none |  | execution_version is a version text, not a commit id; no receipt field holds the commit Shuttle ran from |
| `ending` | `ending.ending`, `ending.reason` | derived | ending: value x16; reason: none x13, value x3 | Treadle's four words are its own decision over every run's ending and the item's expectations; the receipt has seven endings of one run |
| `observed.check.answer` | `ending.ending` | derived | ending: value x16 | only if the check is a real run that ends could_not_start; the check form writes no record (read, not run) |
| `observed.check.reasons[].code` | `ending.reason` | direct | reason: none x13, value x3 | one reason per run, not a list |
| `observed.check.reasons[].detail` | `ending.reason_text` | direct | reason_text: none x13, value x3 | the text names the place by its path |
| `observed.runs[].name` | nothing in the receipt | none |  | the step's or check's name is the item's; the receipt has only the request id |
| `observed.runs[].role` | nothing in the receipt | none |  | header.kind is plain for every run; no fact, step or check role |
| `observed.runs[].mark` | nothing in the receipt | none |  | the item's own mark |
| `observed.runs[].request_id` | `header.request_id` | direct |  |  |
| `observed.runs[].request_record.path` | nothing in the receipt | none |  | the records location and the name form are Treadle's input; the receipt does not name its own path |
| `observed.runs[].request_record.sha256` | nothing in the receipt | none |  | no hash of either record is written; Treadle would hash the files |
| `observed.runs[].outcome_record.path` | nothing in the receipt | none |  | as the request record's path |
| `observed.runs[].outcome_record.sha256` | nothing in the receipt | none |  | as the request record's hash |
| `observed.runs[].shuttle_ending` | `ending.ending` | direct | ending: value x16 |  |
| `observed.runs[].exit_code` | `execution.exit_code` | direct | exit_code: value x13, none x3 | a run that did not start has none |
| `observed.runs[].executor_seconds` | `execution.duration_executor_seconds` | direct | duration_executor_seconds: value x13, none x3 |  |
| `observed.runs[].whole_seconds` | `execution.started_at`, `execution.ended_at` | derived | started_at: value x13, none x3; ended_at: value x13, none x3 | the receipt's observed_runtime is not built, in every run that started; the seconds here are the difference of started_at and ended_at |
| `observed.runs[].fingerprint_before` | `execution.fingerprint_before` | direct | fingerprint_before: value x13, none x3 |  |
| `observed.runs[].fingerprint_after` | `execution.fingerprint_after` | direct | fingerprint_after: value x13, none x3 | equals fingerprint_before when the run changed nothing; none for a run that did not start |
| `observed.runs[].files_written` | `execution.files_added`, `execution.files_changed`, `execution.files_deleted`, `execution.files_list_kept_file` | derived | files_added: value x13, none x3; files_changed: value x13, none x3; files_deleted: value x13, none x3; files_list_kept_file: not built x13, none x3 | the receipt counts files; the list of names is not built |
| `observed.not_run[].name` | nothing in the receipt | none |  | a step by other is never handed to Shuttle |
| `observed.not_run[].by` | nothing in the receipt | none |  | as above |
| `observed.not_run[].note` | nothing in the receipt | none |  | as above |
| `observed.between_runs[].after` | `header.request_id` | derived |  | the run before |
| `observed.between_runs[].before` | `header.request_id` | derived |  | the run after |
| `observed.between_runs[].same` | `execution.fingerprint_after`, `execution.fingerprint_before` | derived | fingerprint_after: value x13, none x3; fingerprint_before: value x13, none x3 | after of one run against before of the next; every one in the results is true; a refused run has no fingerprints, so nothing was compared across a refusal |
| `observed.between_runs[].files` | nothing in the receipt | none |  | the receipt gives no file names; git in the place would |
| `observed.shuttle_fields.set` | nothing in the receipt | none |  | Treadle's own record of the document it wrote |
| `observed.shuttle_fields.read` | nothing in the receipt | none |  | Treadle's own record of what it read |
| `judged.by` | nothing in the receipt | none |  | no judge in the receipt |
| `judged.result` | nothing in the receipt | none |  | as above |
| `judged.reasons` | nothing in the receipt | none |  | as above |

Receipt against the outcome (the fields with no place are grouped by the states seen):

| receipt field | states seen | place in the outcome |
|---|---|---|
| `header.request_id` | plain value (no state) | `observed.runs[].request_id`, `observed.between_runs[].after`, `observed.between_runs[].before` |
| `ending.ending` | value x16 | `ending`, `observed.check.answer`, `observed.runs[].shuttle_ending` |
| `ending.reason` | none x13, value x3 | `ending`, `observed.check.reasons[].code` |
| `ending.reason_text` | none x13, value x3 | `observed.check.reasons[].detail` |
| `execution.started_at` | value x13, none x3 | `attempt.started`, `observed.runs[].whole_seconds` |
| `execution.ended_at` | value x13, none x3 | `attempt.ended`, `observed.runs[].whole_seconds` |
| `execution.duration_executor_seconds` | value x13, none x3 | `observed.runs[].executor_seconds` |
| `execution.fingerprint_before` | value x13, none x3 | `observed.runs[].fingerprint_before`, `observed.between_runs[].same` |
| `execution.fingerprint_after` | value x13, none x3 | `observed.runs[].fingerprint_after`, `observed.between_runs[].same` |
| `execution.files_added` | value x13, none x3 | `observed.runs[].files_written` |
| `execution.files_changed` | value x13, none x3 | `observed.runs[].files_written` |
| `execution.files_deleted` | value x13, none x3 | `observed.runs[].files_written` |
| `execution.files_list_kept_file` | not built x13, none x3 | `observed.runs[].files_written` |
| `execution.exit_code` | value x13, none x3 | `observed.runs[].exit_code` |
| 11 fields: `header.record_id`, `header.record_type`, `header.time`, `header.thread`, `header.round`, `header.parent_session`, `header.asked_by`, `header.kind`, `header.executor_name`, `header.record_version`, `request.input` | plain value (no state) | no place in the outcome |
| 1 field: `ending.failed_step` | none x13, value x3 | no place in the outcome |
| 4 fields: `ending.receipt_id`, `execution.execution_version`, `execution.host`, `execution.input_hash` | value x16 | no place in the outcome |
| 13 fields: `ending.everything_stopped`, `execution.duration_gates_seconds`, `execution.duration_opening_freeze_seconds`, `execution.duration_closing_freeze_seconds`, `execution.changed_nothing`, `execution.standard_output_kept`, `execution.standard_error_kept`, `execution.setup_part`, `execution.instruction_part`, `execution.closing_part`, `executor_driver.executor_driver_name`, `executor_driver.executor_driver_version`, `executor_driver.tool_made_own_commits` | value x13, none x3 | no place in the outcome |
| 7 fields: `execution.observed_runtime`, `execution.duration_delivery_seconds`, `execution.delivered`, `execution.delivery_branch`, `execution.delivery_branch_reason`, `execution.peak_memory_bytes`, `execution.processor_time_seconds` | not built x13, none x3 | no place in the outcome |
| 52 fields: `execution.reference_hashes`, `execution.session_file_kept_at`, `execution.final_message_kept`, `execution.instruction_sent_kept`, `execution.instruction_statement_file_kept`, `execution.setup_sent_kept`, `execution.setup_standard_output_kept`, `execution.setup_standard_error_kept`, `execution.setup_final_message_kept`, `execution.closing_sent_kept`, `execution.closing_standard_output_kept`, `execution.closing_standard_error_kept`, `execution.closing_final_message_kept`, `execution.statement_asked_by`, `execution.anomalies`, `execution.teardown_failure`, `execution.stop_reason`, `execution.stop_asker`, `execution.setup_questions_version`, `execution.closing_questions_version`, `execution.setup_tokens_in`, `execution.instruction_tokens_in`, `execution.closing_tokens_in`, `execution.framework_tokens_in`, `execution.setup_tokens_out`, `execution.instruction_tokens_out`, `execution.closing_tokens_out`, `execution.framework_tokens_out`, `execution.setup_tokens_cached`, `execution.instruction_tokens_cached`, `execution.closing_tokens_cached`, `execution.framework_tokens_cached`, `executor_driver.tool_version`, `executor_driver.model`, `executor_driver.effort`, `executor_driver.tokens_in`, `executor_driver.tokens_out`, `executor_driver.tokens_cached`, `executor_driver.activity`, `executor_driver.session_id`, `executor_driver.refused_actions`, `executor_driver.quota_level`, `executor_driver.vendor_limit_reached`, `executor_driver.vendor_limit_reset`, `executor_driver.load_lists_differ`, `executor_driver.load_lists_kept_file`, `executor_driver.changed_self_loaded_file`, `executor_driver.waiting_question`, `executor.statement_state`, `executor.statement_hash`, `executor.statement_location`, `executor.claim` | none x16 | no place in the outcome |
| 1 field: `execution.signal` | cannot tell x13, none x3 | no place in the outcome |

Not seen in any run, read in Shuttle's text only (read, not run): the endings
`time_limit`, `memory_limit`, `stopped_from_outside`, `asked_for_a_human` and
`execution_failed`; any state of `signal` other than `cannot tell`; the check form's
output (it writes no record); other refusal reasons.

## What the outcome shape lacks

- No place for a starting fact's run. `runs[].role` is `step` or `check`, but each
  fact is a Shuttle run with a receipt of its own, and the item's verdict on it
  (executor exit against `expect.exit_code`) is Treadle's own comparison with no field.
  `ending` has `stopped_at_step`, not "stopped at a fact".
- No place for tries. A refused run, a retry under a new request id and the first
  success were three records for one document. `runs[].name` repeats and nothing marks
  which try it was or why there was another.
- Two exit codes, one field. `exit_code` is read here as the executor's exit. Shuttle's
  own process exit (0, 1 or 2) differs from it (2 when the executor exited 1) and has no field.
- A run with no record. The retry with a reused request id gave exit 1, left the records
  folder's 2 files for that id unchanged and wrote one line on standard error; `outcome_record` and `request_record` (path and sha256)
  are required and there is nothing to point at.
- What was done between runs. `between_runs` has `after`, `before`, `same` and `files`;
  the step taken (here a reset of the place) has no field. Every `same` in the results is
  true: a refused run has no fingerprints, so nothing was compared across a refusal.
- Files written is a list of names; the receipt gives counts only.
- `ending` is four words for the attempt. A refusal that came at a run, not from the
  check form, would have to be read as `refused_by_check`, or as `shuttle_failed`;
  the shape does not say which.
- `check.reasons` is a list; a refused run's receipt holds one reason and one text.

## What the receipt lacks that the outcome wants

- The commit Shuttle ran from (`execution_version` is a version text, `0.0.1`).
- Anything of the item: its id, the step's name, role or mark, the hash of the item file.
  The receipt knows the request id and `kind` `plain`.
- The path and hash of either record.
- The list of files written (`files_list_kept_file` is `not built`) and of files
  that differ between runs.
- A whole-run time: `observed_runtime` is `not built` (in all 13 runs that started), so
  the outcome's `whole_seconds` can only be derived: the difference of `started_at` and
  `ended_at`.
- Shuttle's own process exit code. It is not a receipt field; it follows from the ending
  and the executor's exit (Shuttle's README, "The run form's exit code").
- The check form's answer: it writes no record (read, not run).
- Why a fact failed: only the executor's exit code and kept output files (state `value`
  with a path and hash, withheld here), no reason.
- For a refused run: no opening fingerprint (`none`), no times, no exit code.

## What had to happen between runs on one place

- Fact to fact, and fact to step: nothing. Those runs are `changes_to_place: not`
  or changed nothing; the next run was accepted, and the place's opening commit was the
  same each time.
- After a step that changed the place: the next run (the check) was refused,
  `place_has_uncommitted_changes`, naming the changed file. A record was written,
  the process exit was 2, no executor started, and the request id was used up.
- Only one step was tried: a mixed reset (`git reset --mixed <commit> --`) of the place
  to the previous run's closing commit (its `fingerprint_after`). The reset alone was not
  enough: the run after it, with the same request id, was refused for the used id.
  Acceptance came with the reset plus a new request id. Untried: starting the next run
  from a fresh working copy at the closing commit; committing the files in the place
  another way; other resets (hard, soft); a new request id without the reset. The
  experiment does not say which of these would be enough or smallest.
- What the mixed reset does, read from a place of the rerun (git run in the place, not a
  record): before it the branch head was the place's opening (base) commit and the changed
  file was there as an uncommitted change. After it the branch (`main`) points at the
  commit Shuttle made when the run ended, the closing commit, whose parent is the base
  commit, so it sits one commit above the base. The working files are untouched (one
  hash over every file outside `.git`, taken before and after, is the same) and `git status`
  is clean. The script records these reads for each reset under `between_runs` in
  `results.json` (`place_reads_around_the_step`), all true in every sample that had a step.
  The next run's opening fingerprint then equalled the previous run's closing one (`same`
  true).
- The same document with the same request id again: refused, exit 1, one line on
  standard error that the id was already used. The records folder held the same 2
  files for that id (the first refused try's request and outcome records) before and
  after the attempt, with the same hashes, so the attempt wrote no record. A new request
  id was needed.
- Where Shuttle keeps its closing commit, read from the place after each run that
  changed it (git's `for-each-ref` on `refs/shuttle/freeze/`, recorded as
  `place_reads_after_the_run` in `results.json`): one reference matching that pattern
  existed in the place, it pointed at the run's closing fingerprint, the closing commit's
  parent was the run's opening commit, and the branch head was not that commit. So the
  closing commit is kept as a reference in the place's own repository, which stays; it is
  not the place's branch head. Shuttle's opening fingerprint is the place's own commit
  (its README), so without the reset the next run would open at the branch head, not at
  the closing commit. That was not seen: the run after the step was refused before it
  had a fingerprint.
- `between_runs[].same` is true in every comparison in the results. A refused run has no
  fingerprints, so nothing was compared across a refusal, and a `same` of false never came
  up; the table cannot say what would have been seen without the reset.
- One records folder held the records of every run on a place; ids only had to be
  different.

## What this does not test

- No model, no judge, no statement: the `command` driver and kind `plain` only, with
  commands that exit at once. Nothing about a coding-agent driver, a build run, gates,
  a delivery, a time limit or a memory limit.
- No Treadle outcome file is made: the mapping is the result, and building the run call
  is later work.
- One machine, one Shuttle commit, one pass of each sample. The timings are of tiny
  commands.
- The check form is not run here (see the earlier experiment).
- Only one way of making a place acceptable again was tried (a mixed reset), and it was
  not enough alone; the alternatives are listed above as untried.
- A refusal at one document and the reuse of a request id were each seen three times,
  once per sample that has a step; a different item could behave otherwise.
- The control run was made once, for one fact. `test -w .git` exited 1 with changes to
  the place allowed or not; why is read from Shuttle's README (the place's git folders
  are read-only in the box), not shown by a run of something else.
