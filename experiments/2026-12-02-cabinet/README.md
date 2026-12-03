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
`python3 -m shuttle check` on each and prints the table. It writes `results.md`
and, with Shuttle's full output, `results.json` in the output folder. Exit 0:
every check ran, whatever it answered (a refusal is a result). Exit 1: some
check could not run; the table is then headed as not a result, and such a row
is never read as a refusal. Exit 2: wrong arguments, or no Shuttle package in
the folder named. In the table, a path of the machine is written `<cabinet>`.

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
| a-relative-path | a reference whose path is relative | refused: reference_missing (reference 'builder-handback.md' could not be read) |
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
| g-same-file-two-names | one file listed under two names | accepted |
| g-two-files-one-name | two different files listed under one name, each with its own right hash | refused: reference_hash_mismatch (reference 'role' does not match its hash and size) |
| g-same-reference-twice | one reference listed twice, whole | accepted |
| g-two-files-one-name-reversed | the same two files under one name, in the other order | refused: reference_hash_mismatch (reference 'role' does not match its hash and size) |
| g-one-name-wrong-hash-second (control) | two files under one name, the second with a wrong hash | refused: reference_hash_mismatch (reference 'role' does not match its hash and size) |
| g-one-name-wrong-hash-first (control) | two files under one name, the first with a wrong hash | refused: reference_hash_mismatch (reference 'role' does not match its hash and size) |

How to read them: the check reports the first refusal it finds, so a document
with two faults shows one. The variants are grouped by letter: a, every file as
a reference; b, `reach`; c, a folder as a reference; d, a wrong hash; e, made-up
fields; f, both layers with an instruction; g, names.

## What happens at run time (read, not run)

Nothing here was run. This is from Shuttle's README and code at the commit
above (`README.md`, sections "The statement and the references" and "The
executor's reach"; `shuttle/core/notice.py`; `shuttle/shell/input_checks.py`).

- References (variants a, f, g that were accepted). Each reference's path is
  visible to the executor, read-only, at its own path. The notice that Shuttle
  adds after the instruction (sent on the executor's standard input) lists
  `name: path` for each reference, in the order given, and says that a
  reference wins over a file of the same name in the place. The request record
  holds the exact input text, so it holds every name, path, hash, size and
  `hash_source` as given. The outcome record's `reference_hashes` is each
  reference's hash by name, as the check before the start found it.
- `reach.visible` (variant b, accepted). Each listed folder is visible
  read-only; the executor can read everything in it. The notice does not
  mention these folders (it lists references only), so the executor is not told
  they are there. The request record holds the folder paths as given. Nothing
  records a hash of a folder, or which files it held when the run started.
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
- Name any number of files this way, including every file of a folder, one
  entry each (variant a). A name may hold a slash (a-slash-names).
- Make a folder visible, read-only, by its absolute path (variant b), with no
  hash.
- Give an instruction with its hash (kind plain: both or neither; kinds build
  and judge: both, and a statement location).
- List the same file under two names (g-same-file-two-names), and the same
  reference twice (g-same-reference-twice).
- The order of references is kept in the notice; the check accepts either
  order (a-all-files-reversed).

## What it cannot say today

- A folder at a hash. A folder as a reference is refused (the answer says a
  folder has no hash yet). A made-up field naming a folder, or a hash of one,
  is refused as unknown, at the top of the document, in a reference and in
  `reach` (variants e, b-reach-with-hash).
- A folder made visible and pinned together. `reach` lists paths only; the
  record has the path and no content, so nothing in the document pins what the
  folder holds: a file added to it or changed in it is not caught by any check
  the document can ask for.
- Which layer a file belongs to. A reference has a name, a path, a hash, a size
  and a `hash_source`, and no other field; role and model files differ only by
  their names.
- Two different files under one name, even each with its right hash (g-two-files-one-name,
  in either order). Reading `shuttle/shell/input_checks.py`: the check keeps one
  hash and size per name, the last one read, and compares every reference of
  that name to it, so only identical bytes can share a name. The outcome
  record's `reference_hashes` is also by name.
- Any statement of what a role or model folder is for. Shuttle hands over
  files; the executor is told a name and a path, not that a file is a rule or a
  wording note.
- A record that shows the folders by their own identity. What a record shows is
  per-file hashes (references) or paths (reach), never a folder's hash, never a
  list of the files a folder held, and never the layers in a stated order
  apart from the order of the references' entries in the request record.
- A reference given by a relative path, or one with no `hash_source`: both
  refused (a-relative-path, a-no-hash-source).

## What this does not test

- Nothing is run. No executor is started, so nothing shows what an executor can
  in fact see or read in a box; the run-time section is Shuttle's own text, not
  an observation.
- Only the `command` driver is used. No vendor driver and no coding agent was
  built into a document, so nothing is said about how a vendor's tool would use
  a reference or a visible folder, or about what a vendor driver adds to the
  box.
- Only the check form's answer is read. A check says what a run would refuse
  now, not what a run would do. It passes no judgment on a role's or a model's
  wording.
- The documents are made against a folder of this repository; a cabinet that
  lives elsewhere (a home folder, a temporary folder, a different checkout) can
  meet other refusals (`reach.visible` folders under the home folder, for
  example, have their own rules in Shuttle's README) that these variants did not
  try.
