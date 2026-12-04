"""Runs the private-text scan on the staged content of every added, copied, modified, renamed or type-changed
file, read from the index. Used by the pre-commit hook (and so by pre-merge-commit).

Usage: staged_scan.py <scan program>

The staged list is read NUL-delimited from `git diff --cached --raw -z`, so any file name is
handled as it is. Each file is read by its staged blob id, never by name (git would read a name
such as `0:x` as stage 0 of `x`); the name goes only into messages. A staged file whose content
cannot be read is a refusal, never a clean file. Exit 0 when every file passes,
1 otherwise. Standard library only.
"""

import subprocess
import sys


def refuse(text):
    print(f"commit refused: {text}", file=sys.stderr)


def staged_files(raw_output):
    """(new-side blob id as text, new path as bytes, new mode as bytes) for each entry of `git diff --raw -z`."""
    tokens = raw_output.split(b"\0")
    found = []
    i = 0
    while i < len(tokens) and tokens[i].startswith(b":"):
        fields = tokens[i].split()
        paths = 2 if fields[4][:1] in (b"R", b"C") else 1
        found.append((fields[3].decode("ascii"), tokens[i + paths], fields[1]))
        i += 1 + paths
    return found


def main(argv):
    if len(argv) != 2:
        refuse("staged_scan.py needs the scan program as its one argument")
        return 1
    scan = argv[1]
    listing = subprocess.run(
        ["git", "diff", "--cached", "--raw", "-z", "--no-abbrev", "--diff-filter=ACMRT"],
        stdout=subprocess.PIPE,
    )
    if listing.returncode != 0:
        refuse("cannot list the staged files")
        return 1
    bad = False
    for blob_id, raw, mode in staged_files(listing.stdout):
        shown = ascii(raw.decode("utf-8", "backslashreplace"))
        if mode == b"160000":
            refuse(f"a staged submodule is not scanned, so it is refused: {shown}")
            bad = True
            continue
        blob = subprocess.run(
            ["git", "cat-file", "blob", blob_id], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        if blob.returncode != 0:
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
