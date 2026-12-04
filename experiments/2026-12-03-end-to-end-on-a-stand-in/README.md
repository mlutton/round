# One item, start to outcome, on a stand-in

Treadle takes one item and runs it through Shuttle: some starting facts, a command
step, a step done by a named role, the item's checks, a judge, and an outcome. This
experiment does all of that end to end with no vendor model. Shuttle's `command`
driver runs two small scripts that play the builder and the judge. The point is to
find out what an item and an outcome need before the model-run slice is specified,
so the last section of this file ("What the spec needs") matters as much as the code.

It is a prototype. Nothing in `treadle/`, `treadle/data/` or the shape language is
changed. The item and outcome shapes it uses are its own, in this folder, written in
Treadle's shape language (`item_shape.json`, `outcome_shape.json`).

## What the command does

```
SHUTTLE_CHECKOUT=<folder holding a Shuttle checkout> \
  python3 experiments/2026-12-03-end-to-end-on-a-stand-in/run_item.py \
  <item file> <new output folder> [--steer pass|fix|cannot-start]
```

In order, each as its own Shuttle run in its own fresh place:

1. each starting fact, as a command run (kind `plain`, the place read-only); a fact whose
   exit code is not the one the item expects ends the pick (`facts_not_met`);
2. each step: a command step is a command run; a role step is a `build` run played by the
   builder script, with Treadle's instruction and the role and model files as
   hash-checked references;
3. each of the item's checks, as a command run by Treadle;
4. the judge, always, as a `judge` run played by the judge script. Its instruction holds the
   ask, the cases, what is outside the work, and the check results as observed facts;
5. the outcome, `outcome.json`. When the verdict is fix, a new item linked to this one
   with the link `fix` is written too, and the pick ends there; nothing goes round again.

`--steer` steers the stand-in: `pass` (the builder writes a correct file), `fix` (it
writes one that is wrong in one case, so a check fails and the judge says fix),
`cannot-start` (the builder's program is not there, so Shuttle cannot start that run).
The builder claims `done` in every case; the judge decides from the check results in its
instruction. Exit 0 means an outcome was written, whatever its ending. The command prints
one line per run, then `ending: <word>`.

Every place after the first is made from the closing commit Shuttle left in the previous
place's own repository, fetched from `refs/shuttle/freeze/<previous request id>` into a
new folder and checked out. When a run changed nothing, Shuttle makes no reference, and
the new place is made from the head of the previous place, which is that run's closing
commit. No place is reused, and no reset is used.

One module, `shuttle_link.py`, builds Shuttle's input documents, starts Shuttle and reads
its records. It reads only record version 12 and refuses any other before it reads a
field other than the version (`RecordVersionRefused`; the pick then ends as
`record_refused`). `pick.py` holds the flow, the places, the instructions and the outcome.
A test fails if `pick.py` or `run_item.py` contains any of a short list of Shuttle field
names; it does not catch every one. `pick.py` still holds Shuttle's ending words
(`ended_by_itself`, `could_not_start`) and the freeze reference prefix.

## Layout

- `sample/`: the item (`item.json`) and its fixture (`place/`): a stub `slugify` and three tests.
- `cabinet/`: `roles/<role>/`, `models/<model>/` and `routing.json`, beside each other.
- `stand_in/`: `builder.py` and `judge.py`, the scripts Shuttle's command driver runs.
- `item_shape.json`, `outcome_shape.json`: the prototype's own shapes.
- Tests: `tests/by_value/test_end_to_end_experiment.py`. They need no Shuttle: a stand-in
  for Shuttle runs the real stand-in scripts and makes real closing commits and freeze
  references, so the flow, the places, the outcome and the linked item are really made.

## Recorded against

Shuttle `main` at `76c5685`, record version 12, on 2026-12-03, on one Linux desk machine
that has systemd user scopes and bubblewrap. Run under `ulimit -f 200000; ulimit -v
4000000`, with `TMPDIR` a small folder made for the run. No vendor program started. One
whole pick took about 1.5 seconds.

## The runs

The three runs of the command on `sample/item.json`:

| steer | ending | runs made | checks met | judge verdict | linked item | stopped at |
|---|---|---|---|---|---|---|
| pass | pass | 7 | 2 of 2 | pass | none | |
| fix | fix | 7 | 1 of 2 | fix | `slugify-fix` (link `fix`, sequence 2) | |
| cannot-start | refused | 4 | | no judge run | none | the builder run, `could_not_start`, reason `tool_not_installed` |

Each run, with the executor's exit code and the place's closing commit (first 7 characters).
Every run's opening commit was the previous run's closing commit, as two records say it
(`continues_previous_run` is true in every run after the first).

| run | what | pass | fix | cannot-start |
|---|---|---|---|---|
| r01 | fact: the tests fail before the work | exit 1, 0266695 | exit 1, 0266695 | exit 1, 0266695 |
| r02 | fact: `slug.py` is there | exit 0, 0266695 | exit 0, 0266695 | exit 0, 0266695 |
| r03 | step, command: write the version file | exit 0, f372edd | exit 0, f372edd | exit 0, f372edd |
| r04 | step, role builder: write slugify | exit 0, 96bf9f2 | exit 0, 5a0403f | `could_not_start`, no commit in the record |
| r05 | check: run the tests | exit 0, 96bf9f2 | exit 1, 5a0403f | not run |
| r06 | check: no stub is left | exit 0, 96bf9f2 | exit 0, 5a0403f | not run |
| r07 | judge | exit 0, 96bf9f2 | exit 0, 5a0403f | not run |

Where each later place came from, in the pass run: r02 from the head of r01's place; r03
from the head of r02's; r04 from `refs/shuttle/freeze/slugify-r03` in r03's place; r05 from
`refs/shuttle/freeze/slugify-r04` in r04's place; r06 and r07 from the head of the previous
place. The commit ids for r01 to r03 are the same in all three columns, because the places are made
from the same files with a fixed identity and date.

In the fix run the builder's statement claims `done`, check r05 observed exit code 1, and
the judge's verdict is fix with the reason "The check 'run the tests' did not pass."
Those three are in separate fields of the outcome (`runs[].claimed`, `runs[].observed`
and `checks`, `judge`).

The outcome of each run also holds, for every role run, the sha256 of the instruction sent,
the name, file, sha256 and size of each role and model file sent, and the routing file's
entry for the role. Shuttle's own `reference_hashes` for each reference equalled Treadle's
(`reference_hashes_match` is true in every role run that wrote a record, including the
builder run that could not start in the `cannot-start` run).

## Where the judge's verdict travels

Shuttle's statement has no verdict: `claim` is one of `done`, `partly_done`, `blocked`,
`not_done`, which describe a builder's progress. What the prototype does: the instruction
asks the judge to begin its `summary` with exactly one line, `VERDICT: pass` or
`VERDICT: fix`, and to give each thing to fix as one item of `not_done_as_asked`. The
judge's `claim` is `done` always (the judging is done). Treadle reads the first line of the
kept statement with an exact pattern; anything else is verdict `none`, and the pick ends as
`no_verdict`.

Why this and not another place:

- the `claim` word: it would put the verdict in a field with another meaning. In the earlier
  real judge run in this repository (`2026-12-02-codex-build-and-judge`) the claim was
  `done`, which says the run finished and nothing about the verdict;
- the emptiness of `not_done_as_asked`: a judge that fails the work and lists nothing would
  read as a pass;
- a file in the place: the judge's place is read-only, and a judge changes nothing.

What it costs:

- Treadle parses free text. One wrong character reads as no verdict. Shuttle checks the
  statement's shape and never what the text says, so only Treadle can see a missing line.
  The stand-in writes the line by construction, so a real judge's compliance is not tested.
- The convention is in two places that must agree: the sentence in the instruction
  (`VERDICT_ASK`) and the judge role's file `how-to-give-a-verdict.md`.
- The statement's other required fields mean nothing to a judge (`evidence` asks for commands
  it ran, `failures`, `not_tested`, `feedback`); the stand-in fills them with empty lists
  and `None.`.
- The statement's field names (`summary`, `not_done_as_asked`) are in Treadle's instruction
  wording, so the code that reads them and the sentence that asks for them sit in
  `shuttle_link.py` with the rest of what depends on Shuttle's statement shape.

What the reading does not do, from `shuttle_link.judged`: only the first line of `summary` is
compared, with an exact full match against `VERDICT: pass` or `VERDICT: fix`. Nothing else in
the statement is read for the verdict. So a statement whose first line is `VERDICT: pass` still
reads as pass when `not_done_as_asked` has items, when the judge's `claim` is `blocked` or
`not_done`, or when a later line says `VERDICT: fix`. The judge's `claim` is never read. The
reasons are read only to fill `reasons`. The spec has to decide whether such contradictions
should refuse the verdict (read as `none`, ending `no_verdict`) or be kept as they are, as now.

## What it showed

- A whole pick runs on Shuttle as it is, with the command driver, with no change to Shuttle
  or to Treadle's own code: seven runs, one outcome, and for a fix a linked item.
- A place per run, made from the previous closing commit, needs no reset. The earlier receipts
  experiment needed a reset and a new request id after a run changed the place, because the
  next run was refused for uncommitted changes. A fresh place made from the closing commit
  is clean, and Shuttle accepted all of them.
- Observed and claimed stay apart without effort: the record gives exit code, commits,
  file counts and the kept output; the statement gives the claim.
- A run Shuttle cannot start still leaves a record, with the ending and the reason, and the
  pick can stop on it without a judge run. That record has no commit fields; the pick's own
  record of the commit it made the place from is the only commit for that run.
- The item cannot say what the prototype needs (next section), and the outcome shape needs
  more than the first slice's (also next).

## What it does not show

- No vendor model ran. The stand-in judge decides from exit codes only, so whether a real
  judge follows the verdict line is not known, nor how it uses the check results or the
  references.
- Only the command driver ran. How a real vendor's routing entry maps to Shuttle's executor
  settings is not shown.
- The linked item is written and fits its shape, but it is not run. An item carried from an
  earlier outcome is refused by this prototype (`Unsupported`); making a place from an earlier
  pick's last place is only tested between runs of one pick.
- Shuttle's `check` form was not used, so the outcome has no readiness answer.
- One sample, one machine. A Shuttle call that does not return in time ends as a run with no record (tested with a stub only). Timeouts of the executor, a killed run, a wrong-shaped statement and a record of
  another version were not made to happen live; the last two are covered by tests with made
  records or stubs only.
- A command step that needs a program of its own (the first slice's `{support}`) was not
  tried; the sample's command steps use programs the box shows by default.
- Limits, quota and several picks at once are out of scope.

## Run the tests

```
ulimit -f 200000; ulimit -v 4000000
python3 -m unittest discover -s tests/by_value
```

## What the spec needs

### The item

Against `treadle/data/item.json` (version 0). The prototype's shape is `item_shape.json`.

- **A step says whether it is a command or a role's work.** The first slice's step has
  `by` of `executor` or `other` and a required `command`. The prototype's step has `by` of
  `command` or `role`, a `command` that is null for a role step and a `role` that is null
  for a command step. Evidence: `sample/item.json` has both kinds, and Treadle ran both. The
  shape language can say "role is not blank when by is role" but not "command is a list when
  by is command" or "exactly one of command and role"; `pick.item_problems` checks that in
  code, and a test pins it. The first slice's `by: other` (a step Treadle never runs) and
  `mark` were left out, not tested.
- **Where the first place comes from.** The first slice's `place` has a required `fixture`
  and a required `base_commit`. The base commit is not known when an item is written (the
  place is made afterwards), and `treadle.shell.place.make_place_from_item` ignores it. The prototype drops
  it. With fixed dates and identity the base commit is the same for the same files (0266695
  in all three runs), so the pick can record it instead.
- **Where a later item's place comes from.** A fix item needs `place.carried_from`: the earlier
  item, the closing commit, and the place folder that holds it. Exactly one of `fixture` and
  `carried_from` is given, which the shape language cannot say (checked in code). The item
  cannot name the earlier outcome by hash: the outcome holds the new item's hash, so a hash
  the other way is a cycle. It names the place and the commit instead. The commit's objects
  and its freeze reference exist only in that place's repository, so the place folder has
  to stay on disk until the linked item has run.
- **Time limits for more than steps.** The item carries a limit for a step only. The limit
  for each starting fact (60 s) and each check (120 s) is a constant in `pick.py`, and the
  judge's is in the routing file. An item that wants another cannot say so.
- **Observed facts from the earlier attempt, for a linked item.** The fix item has the old
  ask, the cases and the checks again, empty starting facts and one new paragraph in `ask`:
  the judge's reasons, which are a claim. The only reason in the fix run is "The check 'run
  the tests' did not pass.", and the failing output (which the judge saw) is nowhere in the
  new item. The spec needs a field for what the earlier attempt observed (failing check,
  exit code, output) apart from a claim, and a decision whether `checks` are copied or
  inherited by reference (the first slice has `inherits_checks_from`; the prototype dropped
  it and copied).
- **What fits as it is:** `ask`, `cases`, `checks` (exit code 0 is met), `outside`, `parent`
  with the link `fix`, `starting_facts` with `expect.exit_code`, and `additional_context`.
  `expect.stdout` is implemented but no sample sets it. A step with a `model` or a vendor is
  refused by the shape, so the item names no vendor or model; the one field near Shuttle's is
  `time_limit_seconds`.

### The outcome

Against `treadle/data/outcome.json` (version 0). The prototype's shape is
`outcome_shape.json`.

- **Endings.** The first slice's four words (`ran_all_steps`, `stopped_at_step`,
  `refused_by_check`, `shuttle_failed`) do not say what a pick with a judge ends as. The
  prototype needed seven: `pass`, `fix`, `no_verdict` (the judge ran and no verdict could be
  read), `facts_not_met`, `refused` (Shuttle refused or could not start a run), `stopped` (a
  run ended some other way than by itself with exit code 0) and `record_refused`. It also
  needs `stopped_at`, the request id of the run that ended the pick early.
- **A run is more than a step or a check.** Each run entry needs `phase` (`fact`, `step`,
  `check`, `judge`; the first slice has `step` and `check` only), `by` and `role`, the
  `sent` block (instruction sha256; each reference's name, file, sha256 and size; the routing
  entry used), an `observed` block (the place and where it was made from; Shuttle's ending,
  reason and reason text; exit code; commits before and after; file counts; the record, the
  kept statement, standard output and standard error, each by path and sha256; whether
  Shuttle's reference hashes equal Treadle's), a `claimed` field, and `reading`, Treadle's own
  comparison with what the item expects (a fact's exit code, a check's 0). Paths are relative
  to the output folder, so the outcome can be kept and compared.
- **The builder's statement has no place in the first slice's outcome.** Its `judged` block
  holds one judge's result; the builder's claim has nowhere to go. `claimed` per run holds it,
  apart from `observed`.
- **The judge's run.** The first slice's `judged` is `{by, result, reasons}`. It needs the
  judge's `request_id` (the run itself is in `runs`), the verdict line as written (empty when
  there is none) and the verdict `none` as well as `pass` and `fix`. All of it is the judge's
  claim. The check results stay in `checks`, a separate list, so a verdict that disagrees with
  them is visible and nothing is overridden: a test makes the judge say pass over a failed
  check and the outcome ends `pass` with the check recorded as not met. The spec has to say
  whether Treadle may hold a pass against a failed check; the prototype does not.
- **"Same place between runs" now that places are fresh.** The first slice's `between_runs`
  (`after`, `before`, `same`, `files`) assumed one place used again and a list of the files
  that differ. With a fresh place per run, `files` has no meaning (what carried over is the
  closing commit) and `same` becomes a statement about two records: the next run's commit
  before equals the previous run's commit after (`continues_previous_run`, true in every run
  after the first in the three runs). Alongside it each run needs its own place, the commit
  the place was made from, and how (the fixture, a freeze reference, or the head when the run
  changed nothing). A refused run has no commit fields in its record, so for it only Treadle's
  own record of what it made the place from exists.
- **The linked item.** `linked_item` (id, link, file and sha256), null unless the verdict is
  fix.
- **What is carried over from the first slice unchanged:** `item_sha256` (the prototype keeps
  `item_id` and the hash and not the whole item), the attempt's times and the two commits.
  `attempt` also holds the routing file's sha256 and the record version accepted (12).
  `observed.check` (the readiness answer) and `shuttle_fields` were not exercised.

### What the prototype needed from Shuttle and did not have

- **A verdict in the statement.** See "Where the judge's verdict travels". A caller-supplied
  statement shape would remove the parse, the duplicated sentence and the meaningless fields.
- **The statement's path as data.** The command driver's notice gives the path in a sentence;
  both stand-in scripts find it with the pattern `at this exact path: (\S+)`. A script that
  plays a model has no other way to learn it.
- **The freeze reference's name in the record.** The record gives the closing commit and no
  reference name. Treadle builds `refs/shuttle/freeze/<request id>` from Shuttle's README, and
  when a run changed nothing there is no reference at all, so "made from the closing commit"
  has two code paths.
- **A commit for a run that did not start.** `could_not_start` leaves the commit fields empty.
- **A role.** The record's `kind` is `plain`, `build` or `judge`; nothing says which role ran
  or whether a run was a fact or a check. Treadle keeps that itself.
- **What was there and helped:** the kept standard output and error with hashes (the judge's
  instruction carries the tail of each check's output), `reference_hashes` (written even when
  the run could not start), the closing commit under a reference, the statement kept with a
  hash, and the refusal reasons.

- **Things the prototype had to supply that no field of the item gives.**
  - `reach.visible`: a role run's program lives outside the place, so the stand-in folder is
    listed in `reach.visible` for role runs (`pick.py`, `visible=(STAND_IN,)`). The prototype
    never ran a role without it, so what Shuttle does then is not shown. A command step that
    runs a program of its own would need the same, and the item has nowhere to say it.
  - `thread` and `round`: the item's `request` and `sequence` are sent as Shuttle's `thread`
    and `round`. That is a choice; the item shape does not say they are for that.
  - Bytecode: the sample stays clean only because every Python command it runs carries `-B`
    (and the stand-in scripts set `dont_write_bytecode`). A command step run without it would
    write bytecode files into a place whose changes are kept; this was not tried.
  - The cap on the Shuttle call: `RUN_TIMEOUT_SECONDS`, 180 s, is fixed in `shuttle_link.py`,
    not in the item or the routing file, whatever a step's own limit is. A timeout stops only
    the Shuttle process Treadle started (`subprocess.run`'s own kill); what Shuttle's scopes
    do after that is not shown.
  - The item's `outside` list is only text in the instruction. Nothing checks that the work
    kept outside it (a changed test file, say); the checks the item lists are all there is.

### The routing file's shape

`cabinet/routing.json`, beside `roles/` and `models/`, read by Treadle and never sent to
Shuttle: `roles.<role>` with `vendor`, `model`, `effort`, `program` and `arguments`.

- The files a role run sends are every file under `roles/<role>/` and under `models/<model>/`,
  where `model` names the folder. Names are the path in the cabinet without the extension and
  with `-` for `/` (`roles-builder-how-to-hand-back`).
- `program` and `arguments` exist only because the vendor is a script. A real vendor entry
  would have no program; so an entry's fields depend on its vendor, and the shape language has
  no way to say that.
- `{stand_in}` and `{steer}` are filled by Treadle. `cannot-start` is not in the routing file:
  `pick.route` adds `.missing` to the builder's program in code.
- The Shuttle kind (`build`, `judge`, `plain`) is not in the routing file. It follows from
  what Treadle is asking for, and `shuttle_link` maps it.
- The judge's time limit is here; a builder's is the step's, in the item.
- Its sha256 is in the outcome, and each role run records the entry used.

### The nine agreed points

All nine held in the code. What changed or was added:

1. **A step is a command or a role's work; an item names no vendor, model or Shuttle field.**
   Held; the near miss is `time_limit_seconds`, and the shape language cannot say "exactly one
   of command and role".
2. **Treadle always runs the judge.** Held. The prototype also had to decide when: after every
   fact, step and check has run to its end. A failed check does not skip the judge; a run that
   does not end by itself, or a step with a non-zero exit code, ends the pick with no judge.
3. **A fresh place per run, from the closing commit under the freeze reference.** Held, with a
   second case: when a run changed nothing there is no reference, and the place is made from
   the head of the previous place. In the pass run, 2 of 6 later places came from a reference
   and 4 from a head. The earlier places must stay on disk for as long as a later item may
   start from them.
4. **Treadle runs the checks and hands the results to the judge as observed facts.** Held. The
   instruction carries each check's exit code and the tail of its output.
5. **Treadle writes the instruction; role and model files are hash-checked references.** Held,
   and Shuttle's `reference_hashes` agreed. The judge's instruction needs a sentence the item
   cannot hold (the verdict line), which lives in `shuttle_link.VERDICT_ASK`.
6. **One routing file.** Held; its shape is above.
7. **The hashes of the role and model files are recorded in the outcome at run time.** Held, per
   run, so the same three hashes repeat in each role run.
8. **A fix verdict ends the pick and writes a linked item.** Held. The linked item is thin: it
   cannot carry what the earlier attempt observed, and it names a place on disk, not an outcome.
9. **What was observed and what an executor claimed are in separate fields.** Held in the outcome.
   It leaks in the linked item, whose `ask` has the judge's reasons in it as text.
