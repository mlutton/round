"""Runs the private-text scan on the staged content of every added, copied, modified or renamed
file, read from the index. Used by the pre-commit hook (and so by pre-merge-commit).

Usage: staged_scan.py <scan program>

The staged list is read NUL-delimited, so any file name is handled as it is, and a staged file
whose content cannot be read is a refusal, never a clean file. Exit 0 when every file passes,
1 otherwise. Standard library only.
"""

import subprocess
import sys


def refuse(text):
    print(f"commit refused: {text}", file=sys.stderr)


def main(argv):
    if len(argv) != 2:
        refuse("staged_scan.py needs the scan program as its one argument")
        return 1
    scan = argv[1]
    listing = subprocess.run(
        ["git", "diff", "--cached", "-z", "--name-only", "--diff-filter=ACMR"],
        stdout=subprocess.PIPE,
    )
    if listing.returncode != 0:
        refuse("cannot list the staged files")
        return 1
    bad = False
    for raw in listing.stdout.split(b"\0"):
        if not raw:
            continue
        shown = ascii(raw.decode("utf-8", "backslashreplace"))
        blob = subprocess.run(
            ["git", "cat-file", "blob", b":" + raw], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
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
