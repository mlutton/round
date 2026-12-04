# One build and one judge run through Shuttle on a real model

Treadle hands each step of an item to Shuttle, a separate program that runs
one executor (here an AI coding agent) in a boundary and writes a record. An
earlier experiment in this folder (`2026-12-02-shuttle-documents`) only
checked that Shuttle accepts the documents; nothing was run. This one ran two
real runs.

The question: does Shuttle's instruction-and-statement path carry a small
build and then a judgment of it, with the role and the model wording handed
over as files? And what does a judge's answer look like in Shuttle's
statement?

## How each run was set up

Both runs were started on 2026-12-02 (the records' UTC times fall on the next
day), on Treadle's clean sample (a two-line `capacity.py` whose `controller_mode`
returns `unknown`, a captured name in `host-filesystem.txt`, and a test file).

| | build run | judge run |
|---|---|---|
| request id | `trial-20261202-codex-build-1` | `trial-20261202-codex-judge-1` |
| `kind` | `build` | `judge` |
| driver | `codex` (version 0.172.0) | `codex` (version 0.172.0) |
| model, effort | `gpt-6-luna`, `low` | `gpt-6-luna`, `low` |
| `time_limit_seconds` | 600 | 600 |
| `network` | `off` | `off` |
| `changes_to_place` | `allowed` | `not` |
| place | the clean sample at its base commit | a second place whose head is the first run's closing commit |
| statement asked by | a closing call | the single call |
| calls made | three: setup, instruction, closing | one: instruction |

Shuttle's README (read, not run) says a `build` run on this driver makes a
setup call, an instruction call and a closing call in one session, the setup
and instruction calls under the one time limit and the closing call under its
own fixed 60 seconds, and that a `judge` run has neither a setup nor a closing
call. The judge run's receipt agrees: setup part `kind_without_setup_call`,
closing part `kind_without_closing_call`.

Which Shuttle ran. The operator who started the runs says both were started
from the git worktree of Shuttle at commit `abf8e24`, not from the plain
export. What can be shown: both copies of Shuttle in the trial folder match
that commit's tree file for file (a reviewer hashed them). No record names the
copy or the commit, because Shuttle's version field is the text `0.0.1`, so
which copy ran rests on the operator's account.

References handed over, in the order the documents list them (every one with
`hash_source` `caller`, hash and size given):

- build: `models-codex-wording`, `roles-builder-how-to-hand-back`,
  `roles-builder-what-a-builder-does`, `roles-builder-when-the-premise-is-wrong`
- judge: `roles-judge-what-a-judge-does`, `roles-judge-how-to-hand-back`,
  `models-codex-wording`

The files are in `cabinet/`. The role files say what a builder or a judge
does and how each hands back; the model file is plain wording guidance.

How the instruction was composed: by hand, from a short task line, the ask,
what "done" means (three cases), a line on what is outside the work, and one
line saying the role file and the model file are references to read first. The
build instruction does not name the sample's test command or say how to run
anything; it only says the test file is not to be changed. It says nothing
about the shape of the statement; Shuttle's own text asks for that. The judge
instruction gives the ask the builder had and the same three cases, and says
the judge may read and run read-only commands. Both are in this folder
(`instruction.md`, `instruction-judge.md`), with the two input documents as
run (`request.json`, `request-judge.json`) with the machine folder replaced by
`<trial>`.

## The two runs

From the outcome records (record version 12). The run's own exit code was 0
for both.

| | build | judge |
|---|---|---|
| ending | `ended_by_itself` | `ended_by_itself` |
| executor `exit_code` | 0 | 0 |
| `everything_stopped` | true | true |
| `duration_executor_seconds` | 19.249 | 15.757 |
| files added / changed / deleted | 0 / 1 / 0 | 0 / 0 / 0 |
| `changed_nothing` | false | true |
| commit before (`fingerprint_before`) | `33e782d19ee4...` | `5f2161805150...` |
| commit after (`fingerprint_after`) | `5f2161805150...` | `5f2161805150...` |
| `statement_state` | `right_shape` | `right_shape` |
| `claim` | `done` | `done` |
| `activity` | 8 | 5 |

For the build run, the setup part took 14.193 s, the instruction part 19.249 s
(equal to `duration_executor_seconds`) and the closing part 6.571 s.

Tokens, from the receipt (`in`, `out`, `cached`):

| | in | out | cached |
|---|---|---|---|
| build, whole run | 215,649 | 1,526 | 198,912 |
| build, setup part | 61,119 | 514 | 53,120 |
| build, instruction part | 131,328 | 780 | 123,520 |
| build, closing part | 23,202 | 232 | 22,272 |
| build, `framework_` (setup plus closing) | 84,321 | 746 | 75,392 |
| judge, whole run | 62,060 | 571 | 57,216 |

The build parts add up to the whole run in all three columns. The judge run's
per-part fields (`setup_tokens_in` and the rest) are all `none`. Shuttle's
README (read, not run) says a part that did not run reads `none`, and so does
every per-part figure of a run with no setup call and no closing call, such
as a `judge` run; it also says the whole-run totals are the session's running
total at the end of the last call, and that the `framework_` figure is the
setup call's plus the closing call's and is not a fixed cost per run.

`results.json` holds every receipt field the two outcome records carry as
state and value; a value that is a path, a host, a session or record id, or a
vendor limit or quota field (`quota_level`, `vendor_limit_reached`,
`vendor_limit_reset`) is shown as "(value withheld)" with its state kept, and
a kept file as its hash. The `input_hash` values are hashes of the original
input documents, so they will not match the committed copies, whose paths are
replaced.

## What it showed

1. The references reached the executor, and their hashes were the ones
   given. In each run's event stream the first command in the instruction call's
   event stream is a `cat` of the cabinet files by their full paths (four in
   the build run, three in the judge run; in the build run the setup call's
   commands come before it), and the command's output is the files' text. The receipt's
   `reference_hashes` equal the hashes in each request, and `sha256` of the
   copies in `cabinet/` gives the same values. Shuttle's README says the
   receipt's hashes are those the check before the start found. What cannot be
   shown from the records is that the files changed what the executor did: a
   builder that left its files uncommitted, did not touch the test file and
   named its command would look the same without them. The setup call's own
   `read_reference` check read a file Shuttle made in its run area, not a
   cabinet file.
2. The paths reached the executor by different routes. The build instruction
   says the reference paths are "in the notice below", but the instruction as
   sent (`instruction_sent_kept`, whose hash is the request's
   `instruction_hash`) has no notice. The paths were in the setup call's text
   earlier in the same session, and the statement's fields in the closing
   call. In the judge run, which has no setup call, the notice is appended to
   the instruction (the session file shows it as "Shuttle notice, version 2")
   with the statement's fields and the paths. One line of it: "Every command
   you give as evidence must be one you ran while doing this work and saw
   succeed".
3. The setup and closing calls took 39.10 % of the build run's input tokens
   (84,321 of 215,649), 48.89 % of its output tokens (746 of 1,526) and 37.90 %
   of its cached tokens (75,392 of 198,912). By part, setup alone took 28.34 %
   of input and closing alone 10.76 %; the instruction call, which made the
   change, took 60.90 %. Input tokens include cached tokens: 198,912 of the
   build run's 215,649 input tokens were cached, 92.24 %. These shares are
   one run's and are not a measure of other runs.
4. Shuttle's closing freeze made a commit of the first place's files, and its
   id is the judge run's `fingerprint_before` (`5f2161805150...`, also the
   build run's `fingerprint_after`). The second place was made at that commit
   by hand, outside Shuttle. The first place's state afterwards was read from
   the place, not from a record: its working file `capacity.py` was still
   modified and uncommitted, and the freeze reference
   `refs/shuttle/freeze/<request id>` pointed at that commit, whose message is
   "shuttle: the files of the place at the end of request ..." with the base
   commit as its parent. The second place's history is those two commits.
5. The builder's statement came from the closing call and matches the shape
   (`statement_asked_by` is `closing_call`). `not_tested` is
   `["The test file was not run."]`. Its one evidence entry's command is
   `python -c 'from capacity import controller_mode; cases = [("cgroup2fs", "unified"), ("cgroupfs\n", "legacy"), ("tmpfs", "unknown")]; results = [...]; assert all(...)'`
   (the full text is in `statement.json`), the same command the event stream
   shows the executor ran, with exit code 0. Afterwards, by hand and outside
   Shuttle, the sample's own test (`python3 -m unittest` on a copy of the
   closing commit's files) ran 3 tests and passed; that run is not in any
   Shuttle record. The operator also says the item's own check (the sample's
   test command) was run by hand on the second place before the judge run and
   passed: 3 tests. That too is the operator's account, not a record.
6. The judge's statement: the judge's `claim` is `done`. Reading: it tells a
   reader the run finished and says nothing about the verdict. The statement has no verdict field. The verdict for each case is
   only prose inside the evidence entries: "Unified: met. ...", "Legacy: met.
   ...", "Unknown: met. ...". All three entries give the same `command`,
   `cat capacity.py && cat host-filesystem.txt && cat test_capacity.py`, and
   `not_tested` is `["I inspected the implementation and test assertions but
   did not run the test suite."]`. The judge read files and ran nothing that
   executes the code; the stream shows three commands: the `cat` of the
   references, a file listing and the `cat` above. Its evidence for the unknown case
   cites `test_unknown`, which in the sample calls `controller_mode("tmpfs\n")`;
   the case as given in its instruction is `tmpfs` with no newline, and the
   statement does not mention the difference. The judge's last message in the
   stream is the statement itself (`statement_asked_by` is `single_call`).
7. Fields that were not values, in both runs.
   - `not built`: `observed_runtime`, `duration_delivery_seconds`,
     `files_list_kept_file`, `delivered`, `delivery_branch`,
     `delivery_branch_reason`, `peak_memory_bytes`, `processor_time_seconds`.
   - `cannot tell`: `signal`, `refused_actions`, `load_lists_differ`,
     `load_lists_kept_file`, `changed_self_loaded_file`.
   - `none`, both runs: `reason`, `failed_step`, `reason_text`, `anomalies`,
     `teardown_failure`, `stop_reason`, `stop_asker`, `waiting_question`,
     `instruction_statement_file_kept`.
   - `none`, judge run only: `instruction_sent_kept`, the setup and closing
     kept files (`setup_sent_kept`, `setup_standard_output_kept`,
     `setup_standard_error_kept`, `setup_final_message_kept`,
     `closing_sent_kept`, `closing_standard_output_kept`,
     `closing_standard_error_kept`, `closing_final_message_kept`), both
     `*_questions_version` fields and all twelve per-part token fields.
8. Other things the records show. The model's own final message in the build
   instruction call is a short message of prose, two paragraphs; the statement is the separate
   JSON from the closing call, and they say the same thing. The build run's
   `activity` (8) and the judge's (5) each equal the number of completed items
   in the instruction call's event stream (commands and the model's
   messages). The build run's three setup readiness checks all read `passed`.
   The judge run changed nothing in a place where changes were not allowed
   (`changed_nothing` true, counts 0, same commit before and after). Nothing in
   either record shows a commit made by the tool (`tool_made_own_commits` false).
   The vendor limit and quota fields are withheld in `results.json`, and no value
   for any of them is stated here.

## What it does not show

- One sample, one model at one effort, one run of each kind, no repeat. A
  second run could differ.
- Nothing about a failing or wrong build: the build was right and a judge
  was asked about a right build. Whether a judge says anything but "met", and
  how that would look in the statement, is not seen.
- Nothing about containment beyond what the receipt states: `refused_actions`
  and the load-list fields read `cannot tell`.
- The judge was given the cases in its instruction; it was not asked to
  derive them. It also did not run the code, so its verdicts rest on reading.
- Whether the role and model files improved anything, as noted in point 1.
- The token shares in point 3 are one run's, not a measure of other runs.
- One judge run on a correct build says nothing about judging in general or
  about a wrong build.
- The second place was made by hand, outside Shuttle; only the closing commit
  it started from is in a record.
- Which copy of Shuttle ran rests on the operator's account.

## How this was run

By hand from prepared documents, not by Treadle's code. Each document was
written beforehand and each was then started once with Shuttle's run form;
nothing was repeated. The one kept check output ("check: no refusal found")
is from an earlier form of the build document, before the model and effort
were set. The operator says that after the model and effort were set in both
documents, `check` was run again on the build document, and later on the judge
document after its place was changed to the second place, and each answered
"no refusal found"; those answers were not kept as files. The two documents
are in this folder with the machine folder replaced by `<trial>`. The kept
files (event streams, session files, the text sent) and the outcome records
are not committed; `results.json` was made from the two outcome records with
a short one-off script that is not kept, so there is no script here to rerun.
To compare, read the same `receipt` groups (`ending`, `execution`,
`executor_driver`, `executor`) from your own outcome records, where every field
is `{"state", "value"}`.
