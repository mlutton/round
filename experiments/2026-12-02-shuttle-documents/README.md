# Does Shuttle accept the documents the samples imply?

Treadle hands each step of an item to Shuttle as an input document. Shuttle is
a separate program that runs one command (or one AI coding agent) in a boundary
and writes a record. This experiment asks: does Shuttle, as it is on its `main`,
accept every input document Treadle would write for its four sample items?

Only Shuttle's `check` form is used. It judges an input document the way a run
would and starts no executor, writes no record and claims no request id.

## Run it

You need a Shuttle checkout (or an export of one) and Python 3.12 or later,
which Shuttle's README names as its minimum. That README says Shuttle's boundary
(the run form) needs `systemd-run`, `systemctl` and `bwrap` on the machine; it
does not say whether the check form needs them. This experiment was run on a
machine that has both and did not test without them. Name the checkout in an
environment variable; no path to Shuttle is written in this repository.

```
SHUTTLE_CHECKOUT=<folder holding Shuttle> \
  python3 experiments/2026-12-02-shuttle-documents/check_documents.py <new output folder>
```

For each sample item the script makes the item's place with `treadle.shell.place`,
builds one document per fact, per step the executor does and per check, writes
them to `<output folder>/documents/`, runs `python3 -m shuttle check` on each,
prints the table below and writes it to `results.md` and, with Shuttle's full
output, `results.json` in the output folder. A step whose `by` is `other` is
not handed to Shuttle, so it gets no document.

If the folder named holds no Shuttle package, the script exits 2 before
building anything. If a check prints no recognisable answer line, that row reads
`check could not run: <first line of what was printed>`, never a refusal; the
script then exits 1 and the results file starts with a line saying it is not a
result.

`tests/by_value/test_shuttle_documents_experiment.py` pins the document
building and the reading of the answer; it does not need Shuttle.

## Recorded against

Shuttle `origin/main` at commit `abf8e24f06dbea24b64d747436f06d64859bc54a`
(an export of that commit, not a working tree), on 2026-12-02.

## How a document is built

| Shuttle field | Value |
|---|---|
| `format_version` | 1 (placeholder: the item has no such field) |
| `request_id` | `<item id>-<fact-n, step-n or check-n>` |
| `records_location` | an empty folder made by the script |
| `thread`, `round` | the item's `request` and `sequence` |
| `kind` | `plain` (placeholder: the item has no kind) |
| `time_limit_seconds` | the step's own limit; 60 for a fact and 120 for a check (placeholders: the item gives none) |
| `place` | the place made from the item's fixture |
| `executor` | the `command` driver; the item's command split into program and arguments, `{support}` filled in |
| `changes_to_place` | `not` for a fact, `allowed` for a step and for a check (a choice: the item does not say) |
| `reach` | `{"visible": [<support folder>]}` when the item has a support folder, left out otherwise |

Two documents are controls: the first clean-sample document with an unknown
field, and the same with no `place`. They are meant to be refused; they show
the script reads a refusal when there is one.

## Results

| sample | document | answer |
|---|---|---|
| clean | fact-1 | accepted |
| clean | fact-2 | accepted |
| clean | step-1 | accepted |
| clean | step-2 | not handed to Shuttle |
| clean | check-1 | accepted |
| clean | control-unknown-field | refused: unknown_field (unknown field: vendor) |
| clean | control-no-place | refused: place_missing (the document has no place; give the path of a linked working copy of the repository) |
| unfinished | fact-1 | accepted |
| unfinished | step-1 | accepted |
| unfinished | check-1 | accepted |
| wrong-premise-a | fact-1 | accepted |
| wrong-premise-a | fact-2 | accepted |
| wrong-premise-a | step-1 | accepted |
| wrong-premise-a | check-1 | accepted |
| wrong-premise-b | fact-1 | accepted |
| wrong-premise-b | step-1 | accepted |
| wrong-premise-b | check-1 | accepted |

## What this means for Treadle

- All 14 documents built from the samples were accepted: every fact, step and
  check, with `reach`, `changes_to_place`, the id form and the time limits as
  above. Nothing in the samples needed a refusal fixed, so there is no
  second, changed variant. Only the two controls were refused.
- The documents hold up with absolute program paths such as `/usr/bin/python3`
  and a `reach` folder inside the repository checkout. A machine whose
  interpreter lives somewhere Shuttle's box would not show gets a refusal
  (`program_not_visible`) that this run could not produce.
- Fields of an item with no place in a Shuttle document: `ask`, `cases`,
  `outside`, `parent`, `inherits_checks_from`, `additional_context`, a fact's
  `expect` (Shuttle takes no expected exit code or output for a command run),
  a step's `mark`, `by` and `note`, and a step or fact's `name`. Treadle has to
  keep these itself.
- Fields Shuttle requires or offers that an item cannot supply: `format_version`,
  `kind`, and the time limit of a fact or a check. Shuttle also has `instruction`
  and `instruction_hash`, `references`, `gates`, `statement_location`,
  `environment`, `memory_limit_bytes`, `network`, `freeze_limit_seconds`,
  `parent_session`, `asked_by` and, for a coding-agent executor, a model and an
  effort; the item shape has no field for any of them.
- The item's `place.base_commit` is not part of a document; Shuttle only needs a
  clean checkout with at least one commit.
- Each fact, step and check is its own document and so its own run; nothing
  here ties them into one item.

## What this does not test

- Nothing is run. No executor is started, no command from an item executes, no
  record is written, no request id is claimed.
- A passing check says what a run would refuse now, not what will happen after
  the launch. Nothing is learned about what a run observes, what its records
  hold, how Treadle would read them, or whether a command behaves the same in
  Shuttle's box.
- Only the `command` driver and kind `plain` are covered, not a coding-agent
  driver, a judge or a build.
- No `gates` are used, and the place and records live in a temporary folder.
