"""Runs the private-text scan on the new content of every staged entry, read from the index.
Used by the pre-commit hook (and so by pre-merge-commit).

Usage: staged_scan.py <scan program>

Every staged entry is listed (no status filter) and `what_to_do` names what happens to it:
  let through  a deletion: it has no new content
  scan         added, copied, modified, renamed or type-changed, with the mode of a file, an
               executable file or a symlink
  refuse       a submodule, and any status, mode or blob id there is no branch for
An entry to be scanned is still refused when the staged object is not a blob (`why_not_a_blob`).
Every git call runs with replace refs off, so each reads the objects the commit will hold.

The staged list is read NUL-delimited from `git diff --cached --raw -z`, so any file name is
handled as it is. Each file is read by its staged blob id, never by name (git would read a name
such as `0:x` as stage 0 of `x`); the name goes only into messages. A staged file whose content
cannot be read, and a listing that cannot be understood, are refusals, never a clean commit.
Exit 0 when nothing is refused and every scanned file passes, 1 otherwise. Standard library only.

`what_to_do`, `why_not_a_blob` and `staged_entries` are plain functions on values; `main` runs git
and the scan.
"""

import os
import subprocess
import sys
from typing import NamedTuple

SCAN, LET_THROUGH, REFUSE = "scan", "let through", "refuse"

SCANNED_STATUSES = ("A", "C", "M", "R", "T")
SCANNED_MODES = ("100644", "100755", "120000")  # file, executable file, symlink
SUBMODULE_MODE = "160000"
NO_MODE = "000000"


class Entry(NamedTuple):
    """One entry of `git diff --raw`: the fields of its line, and the new path."""

    status: str  # the letter, then the similarity score where git prints one
    old_mode: str
    new_mode: str
    old_id: str
    new_id: str
    path: bytes


def what_to_do(entry):
    """(SCAN, LET_THROUGH or REFUSE, why) for one staged entry. The why is empty unless refused."""
    letter, score = entry.status[:1], entry.status[1:]
    no_new_id = not entry.new_id.strip("0")
    unknown = (
        REFUSE,
        f"no rule for status {entry.status!r} with new mode {entry.new_mode}, so it is refused "
        "(resolve a conflict and git add the file, or unstage it)",
    )
    if score and not score.isdigit():
        return unknown
    if letter == "D":
        return (LET_THROUGH, "") if entry.new_mode == NO_MODE and no_new_id else unknown
    if letter not in SCANNED_STATUSES:
        return unknown
    if entry.new_mode == SUBMODULE_MODE:
        return REFUSE, f"a staged submodule is not scanned, so it is refused (status {entry.status!r}; unstage it)"
    if entry.new_mode not in SCANNED_MODES or no_new_id:
        return unknown
    return SCAN, ""


def why_not_a_blob(object_type):
    """The refusal for a staged object of this git type; empty for a blob.

    Read as a blob, a tag id gives the content it points at, while the commit holds the tag."""
    if object_type == "blob":
        return ""
    return f"the staged object is a {object_type}, not a blob, so it is refused (unstage it)"


def staged_entries(raw_output):
    """The entries of `git diff --raw -z` output. ValueError for output not wholly understood."""
    if not raw_output:
        return []
    tokens = raw_output.split(b"\0")
    if tokens.pop() != b"":
        raise ValueError("the listing does not end with NUL")
    found = []
    i = 0
    while i < len(tokens):
        fields = tokens[i].split()
        if len(fields) != 5 or not fields[0].startswith(b":"):
            raise ValueError("a line of the listing is not an entry")
        old_mode, new_mode, old_id, new_id, status = (f.decode("ascii") for f in fields)
        paths = 2 if status[:1] in ("R", "C") else 1
        if i + paths >= len(tokens):
            raise ValueError("an entry of the listing has no path")
        found.append(Entry(status, old_mode[1:], new_mode, old_id, new_id, tokens[i + paths]))
        i += 1 + paths
    return found


def refuse(text):
    print(f"commit refused: {text}", file=sys.stderr)


def main(argv):
    if len(argv) != 2:
        refuse("staged_scan.py needs the scan program as its one argument")
        return 1
    scan = argv[1]
    # With a replace ref honoured, git would list and read other objects than the commit holds.
    git_env = dict(os.environ, GIT_NO_REPLACE_OBJECTS="1")
    # The two options after --no-abbrev stop git configuration from leaving entries out.
    listing = subprocess.run(
        ["git", "diff", "--cached", "--raw", "-z", "--no-abbrev",
         "--ignore-submodules=none", "--no-relative"],
        stdout=subprocess.PIPE, env=git_env,
    )
    if listing.returncode != 0:
        refuse("cannot list the staged files")
        return 1
    try:
        entries = staged_entries(listing.stdout)
    except ValueError as error:
        refuse(f"nothing was scanned: cannot understand the list of staged files: {error} "
               "(tell the owner; the hook needs a change)")
        return 1
    bad = False
    for entry in entries:
        shown = ascii(entry.path.decode("utf-8", "backslashreplace"))
        action, why = what_to_do(entry)
        if action == LET_THROUGH:
            continue
        if action != SCAN:
            refuse(f"{why}: {shown}")
            bad = True
            continue
        kind = subprocess.run(
            ["git", "cat-file", "-t", entry.new_id],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=git_env,
        )
        if kind.returncode == 0:
            why = why_not_a_blob(kind.stdout.decode("ascii", "replace").strip())
            if why:
                refuse(f"{why}: {shown}")
                bad = True
                continue
        blob = subprocess.run(
            ["git", "cat-file", "blob", entry.new_id],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=git_env,
        )
        if kind.returncode != 0 or blob.returncode != 0:
            refuse(f"cannot read the staged content of: {shown}")
            bad = True
            continue
        done = subprocess.run([scan, "-"], input=blob.stdout, stdout=sys.stderr)
        if done.returncode != 0:
            refuse(f"the private-text scan failed on the staged content of: {shown}")
            bad = True
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
