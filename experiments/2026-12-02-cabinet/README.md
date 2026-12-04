# What can a Shuttle input document say about a cabinet of folders?

Treadle hands each step of an item to Shuttle as an input document. Shuttle is
a separate program that runs one command (or one AI coding agent) in a boundary
and writes a record. Suppose a caller keeps the material a run needs in folders:
one folder per role (what the role does, its rules, how it hands back) and one
per model (how to word things for one vendor and model). Each request would name
the folders it uses, so that Shuttle can hand them to the executor without
understanding them, and so the record shows exactly what a run was given. Call
that set of folders a cabinet.

The question: what can a Shuttle input document say about such folders today,
and what can it not? Only Shuttle's `check` form is used. It judges a document
the way a run would, starts no executor, writes no record and claims no request
id.

## The example cabinet

`cabinet/roles/builder/` (three short files) and `cabinet/models/example/` (two
short files). The text is invented and only illustrative.

## Run it

You need a Shuttle checkout (or an export of one) and Python 3.12 or later. Name
the checkout in an environment variable; no path to Shuttle is written in this
repository.

```
SHUTTLE_CHECKOUT=<folder holding Shuttle> \
  python3 experiments/2026-12-02-cabinet/check_cabinet.py <new output folder>
```

The script makes a place (a small git working copy) from a sample's fixture,
builds one document per variant below, all with the `command` driver and a
program that does nothing, writes them to `<output folder>/documents/`, runs
`python3 -m shuttle check` on each (from the folder holding Shuttle, which
matters for a relative path) and prints the table. It writes `results.md`
and, with Shuttle's full output, `results.json` in the output folder. That
`results.json` is not committed and must not be published: it holds Shuttle's
full output, including the machine's host name. Exit 0:
every check ran, whatever it answered (a refusal is a result). Exit 1: some
check could not run; the table is then headed as not a result, and such a row
is never read as a refusal. Exit 2: wrong arguments, an output folder that
already exists, or no Shuttle package in the folder named. A document with `gates` makes `check` run those commands (Shuttle's README
says the gates are started in the check form); the two gate variants run
`/usr/bin/true` and `/usr/bin/false` and nothing else. A check that runs past the
script's 120 seconds is a could-not-run row ("timed out"), like any other. In the table, a path of the machine is written `<cabinet>`.

`tests/by_value/test_cabinet_experiment.py` pins the whole documents each
variant builds and the reading of the answers; it does not need Shuttle.

## Recorded against

Shuttle `origin/main` at commit `abf8e24f06dbea24b64d747436f06d64859bc54a`
(an export of that commit, not a working tree), on 2026-12-02.

## Results

Each variant starts from one plain-command document and changes one thing. A
"control" is expected to be refused. A "change" is added to show what change
makes Shuttle accept; it is not a variant of the idea.

| variant | what the document does | answer |
|---|---|---|
| a-all-files | every file of both folders, one reference each | accepted |
| a-all-files-reversed | the same references, models first and in reverse order | accepted |
| a-slash-names | the same files, named by their path in the cabinet (roles/builder/role.md) | accepted |
| a-no-hash-source | a reference with no hash_source | refused: missing_setting (a reference needs name, path, hash, size and hash_source) |
| a-relative-path-not-from-shuttle-folder | a reference whose path is relative to the repository, so it names nothing from the folder Shuttle is run from | refused: reference_missing (reference 'builder-handback.md' could not be read) |
| a-relative-path-from-shuttle-folder | a reference whose path is relative and does resolve from the folder Shuttle is run from (right hash and size) | accepted |
| a-missing-file | a reference to a file that is not there | refused: reference_missing (reference 'builder-handback.md' could not be read) |
| b-reach-both-folders | both folders listed in reach.visible | accepted |
| b-reach-cabinet-root | the whole cabinet listed in reach.visible | accepted |
| b-reach-relative | a folder given by a relative path in reach.visible | refused: visible_not_absolute (reach.visible 'cabinet/roles/builder' is not an absolute path; write it from the root, starting with '/') |
| b-reach-missing | a folder that is not there in reach.visible | refused: visible_missing (reach.visible '<cabinet>/roles/nobody' does not exist; give a folder that is there, or take it out) |
| b-reach-a-file | a file, not a folder, in reach.visible | refused: visible_not_a_folder (reach.visible '<cabinet>/roles/builder/handback.md' is not a folder; list the folder that holds it, or take it out) |
| b-reach-with-hash | reach with a hash next to visible | refused: unknown_field (reach has 'hash', which it does not take; its only member is visible, a list of absolute paths of folders to make readable) |
| c-folder-as-reference | a folder where a reference expects a file (hash and size are stand-ins) | refused: reference_missing (reference 'builder' is a folder, and a folder has no hash yet: it is refused as missing; name a file) |
| c-files-instead (change) | the change that makes it accepted: name each file (the same as a-all-files) | accepted |
| d-wrong-hash (control) | a reference whose stated hash is not the file's | refused: reference_hash_mismatch (reference 'builder-handback.md' does not match its hash and size) |
| d-wrong-size (control) | a reference whose stated size is not the file's | refused: reference_hash_mismatch (reference 'builder-handback.md' does not match its hash and size) |
| e-folder-field (control) | a top-level field naming a folder and a hash of the folder | refused: unknown_field (unknown field: cabinet) |
| e-folder-in-reference (control) | a reference entry with an extra field marking it a folder | refused: unknown_field (unknown field in a reference: folder) |
| e-top-level-hash (control) | a top-level cabinet_hash field | refused: unknown_field (unknown field: cabinet_hash) |
| f-plain | both layers, an instruction and its hash, kind plain | accepted |
| f-build | both layers, an instruction and its hash, kind build, with a statement location | accepted |
| f-judge | both layers, an instruction and its hash, kind judge, with a statement location | accepted |
| f-build-no-statement-location | kind build with no statement location | refused: missing_setting (this kind expects a statement: statement_location is needed) |
| f-plain-statement-location | kind plain with a statement location | refused: unknown_field (this kind expects no statement: statement_location is not a field it takes) |
| f-instruction-no-hash | an instruction with no hash | refused: instruction_hash_mismatch (the instruction and its hash must be given together) |
| f-instruction-wrong-hash (control) | an instruction with the wrong hash | refused: instruction_hash_mismatch (the instruction does not match the hash supplied for it) |
| f-no-instruction | both layers and no instruction (kind plain) | accepted |
| f-build-no-instruction | kind build with a statement location and no instruction and no hash | refused: missing_setting (this kind expects a statement: the instruction and its hash are needed) |
| f-judge-no-instruction | kind judge with a statement location and no instruction and no hash | refused: missing_setting (this kind expects a statement: the instruction and its hash are needed) |
| g-same-file-two-names | one file listed under two names | accepted |
| g-two-files-one-name | two different files listed under one name, each with its own right hash | refused: reference_hash_mismatch (reference 'role' does not match its hash and size) |
| g-same-reference-twice | one reference listed twice, whole | accepted |
| g-two-files-one-name-reversed | the same two files under one name, in the other order | refused: reference_hash_mismatch (reference 'role' does not match its hash and size) |
| h-gate-says-yes | a gates entry running /usr/bin/true (exit 0), both layers as references | accepted |
| h-gate-says-no | a gates entry running /usr/bin/false (exit 1), both layers as references | refused: gate_said_no (gate 'no' answered no) |

How to read them: the check reports the first refusal it finds, so a document
with two faults shows one. The variants are grouped by letter: a, every file as
a reference (and the relative path); b, `reach`; c, a folder as a reference; d,
a wrong hash; e, made-up fields; f, both layers with an instruction; g, names;
h, gates. Each document has one change from the plain base, except the gate
variants, which also carry the references. The controls d, e and
f-instruction-wrong-hash change one value each and are refused for that value.
(Two earlier controls, a wrong hash next to a duplicate name, were removed: they
were refused for the duplicate name anyway and isolated nothing; no claim rests
on them.)

## What happens at run time (read, not run)

Nothing here was run. This is from Shuttle's README and code at the commit
above (`README.md`, sections "The statement and the references" and "The
executor's reach", and the line on the check form; `shuttle/core/notice.py`;
`shuttle/shell/input_checks.py`; `shuttle/core/decisions.py`,
`verified_reference_hashes`).

- References (variants a, f, g that were accepted). Each reference's path is
  visible to the executor, read-only, at its own path (README, "The executor's
  reach"). The notice that Shuttle adds after the instruction (sent on the
  executor's standard input) lists `name: path` for each reference, in the
  order given, and says that a reference wins over a file of the same name in
  the place (README, the notice; `shuttle/core/notice.py`). The request record
  holds the exact input text, so it holds every name, path, hash, size and
  `hash_source` as given. The outcome record's `reference_hashes` is the
  document's stated hash of each reference, by name, once the input checks have
  passed (`verified_reference_hashes` in `shuttle/core/decisions.py`; the checks
  having found each file to hold that hash); it is empty when a check refused
  the run or there are no references.
- `reach.visible` (variant b, accepted). Each listed folder is visible
  read-only (README, `reach`); the executor can read everything in it. The
  notice does not mention these folders (it lists references only), so the
  executor is not told they are there. The request record holds the folder paths
  as given. Shuttle records no hash of a visible folder, and nothing about which
  files it held when the run started.
- Gates (variant h). A document's `gates` are commands Shuttle runs before the
  executor starts, in order; the first answer that is not a yes refuses the run
  and its name and answer are the reason text (README, gates). Exit 0 is yes and
  exit 1 is no. So a caller could write its own gate that hashes a folder before
  a run; what the record would then show is the gate's answer (the gate's name
  and yes or no), not a hash. Nothing here wrote or ran such a gate; the two
  variants use programs that look at nothing.
- A cabinet kept inside the place. The README says the opening fingerprint is
  the place's own commit and the closing freeze is a commit of the place's files
  with the opening commit as parent. A cabinet committed inside the place would
  therefore be covered by those commit ids. This was not tried.
- The instruction (variant f). Given with its hash, it reaches the executor on
  standard input before the notice. The request record holds the text and the
  hash as given.
- Kinds `build` and `judge` expect a statement. On the `command` driver the
  statement is a file; Shuttle's extra setup and closing calls are made only for
  a driver that can resume a session, which the `command` driver is not.

## What a request can say today

- Name a file, with its hash and size, as a reference; Shuttle checks both
  before the run and refuses a mismatch (variants d, in the check as well as in
  a run).
- Name several files this way, including every file of a folder, one entry each
  (variant a: five files were tried). A name may hold a slash (a-slash-names).
- Name a file by a relative path, which is read from the folder Shuttle is run
  from: one that resolves there is accepted (a-relative-path-from-shuttle-folder).
  Shuttle's check has no rule against a relative path; one that does not resolve
  from that folder is refused as unreadable, the same as a file that is not
  there (a-relative-path-not-from-shuttle-folder, a-missing-file).
- Make a folder visible by its absolute path (variant b), with no hash. (Read,
  not run: it is read-only to the executor, README "The executor's reach".)
- Give an instruction with its hash (kind plain: both or neither; kinds build
  and judge: both, and a statement location). Kind build or judge with no
  instruction is refused with the instruction and its hash needed
  (f-build-no-instruction, f-judge-no-instruction); kind plain with none is
  accepted (f-no-instruction).
- List the same file under two names (g-same-file-two-names), and the same
  reference twice (g-same-reference-twice).
- The order of references is kept in the notice (read, not run:
  `shuttle/core/notice.py`); the check accepts either order
  (a-all-files-reversed).
- Name gates. A gate that exits 0 gives no refusal and one that exits 1 refuses
  the run as `gate_said_no` (h-gate-says-yes, h-gate-says-no).

## What it cannot say today

- A folder at a hash. A folder as a reference is refused (the answer says a
  folder has no hash yet). A made-up field naming a folder, or a hash of one,
  is refused as unknown, at the top of the document, in a reference and in
  `reach` (variants e, b-reach-with-hash).
- A folder made visible and pinned together by Shuttle itself. Shuttle records
  no hash for a visible folder: `reach` lists paths only, and the request record
  has the path and no content. No built-in check catches a file added to the
  folder or changed in it. A caller can supply its own gate that checks a
  folder (h-gate-says-yes and h-gate-says-no show that a gate is accepted and
  that its answer decides), and the record would then show the gate's answer,
  not a hash (read, not run). A cabinet kept inside the place would be covered
  by the place's own commit ids (read, not run; see above).
- Which layer a file belongs to. A reference has a name, a path, a hash, a size
  and a `hash_source`, and no other field; role and model files differ only by
  their names.
- Two different files under one name, even each with its right hash
  (g-two-files-one-name, in either order). Reading
  `shuttle/shell/input_checks.py` (read, not run): the check keeps one hash and
  size per name, the last one read, and compares every reference of that name to
  it, so only identical bytes can share a name. The outcome record's
  `reference_hashes` is also by name. (No variant isolates a wrong hash next to
  a duplicate name; this is the code reading and the two refusals above.)
- Any statement of what a role or model folder is for. Shuttle hands over
  files; the executor is told a name and a path, not that a file is a rule or a
  wording note (read, not run: `shuttle/core/notice.py`).
- A record that shows the folders by their own identity. What a record shows is
  per-file hashes (references) or paths (reach), never a folder's hash, never a
  list of the files a folder held, and never the layers in a stated order
  apart from the order of the references' entries in the request record (read,
  not run).
- A reference with no `hash_source` (refused: a-no-hash-source).

## What this does not test

- Nothing is run. No executor is started, so nothing shows what an executor can
  in fact see or read in a box; the run-time section is Shuttle's own text, not
  an observation. (The check form did start the two gate commands, the programs
  `true` and `false`.)
- Only the `command` driver is used. No vendor driver and no coding agent was
  built into a document, so nothing is said about how a vendor's tool would use
  a reference or a visible folder, or about what a vendor driver adds to the
  box.
- Only the check form's answer is read. A check says what a run would refuse
  now, not what a run would do. It passes no judgment on a role's or a model's
  wording.
- Gates beyond the two controls: no gate that reads a folder or hashes anything
  was written or run, so what such a gate would record, and whether its limit
  and environment (PATH only) allow it, is not shown.
- The place's commit ids: no cabinet was put inside the place, and no run made
  a commit, so the statement about commit ids is the README's text only.
- A cabinet under a home folder: the documents are made against a folder of this
  repository, and a cabinet that lives elsewhere (a home folder, a temporary
  folder, a different checkout) can meet other refusals (`reach.visible`
  folders under the home folder, for example, have their own rules in Shuttle's
  README) that these variants did not try.
