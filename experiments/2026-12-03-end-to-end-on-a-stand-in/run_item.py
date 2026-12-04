"""Run one item from its starting facts to an outcome, on a stand-in. No vendor model starts.

Usage: SHUTTLE_CHECKOUT=<folder holding a Shuttle checkout> \
    python3 experiments/2026-12-03-end-to-end-on-a-stand-in/run_item.py \
    <item file> <new output folder> [--steer pass|fix|cannot-start]

The output folder must not exist. It gets the places (one per run), the records, the statements,
the Shuttle input documents, `outcome.json`, and, when the verdict is fix, the linked item.

--steer picks how the stand-in scripts behave: `pass` (the builder writes a correct file), `fix`
(it writes a wrong one, so a check fails and the judge says fix), `cannot-start` (the builder's
program is not there, so Shuttle cannot start that run and no judge run is made).

Prints one line per run, then `ending: <word>`. Exit 0: an outcome was written, whatever its
ending (an ending that is not a pass is a result). Exit 2: wrong arguments or setting. Exit 1: the
item could not be run at all (it does not fit its shape, or does something this prototype cannot).
"""

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import os  # noqa: E402

import pick  # noqa: E402
import shuttle_link  # noqa: E402

USAGE = "usage: run_item.py <item file> <new output folder> [--steer pass|fix|cannot-start]"


def commit_of(folder: Path) -> str:
    done = subprocess.run(
        ["git", "-C", str(folder), "rev-parse", "HEAD"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )
    return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else "unknown"


def main(argv: list[str]) -> int:
    steer = "pass"
    args = list(argv)
    if "--steer" in args:
        at = args.index("--steer")
        if at + 1 >= len(args):
            print(USAGE, file=sys.stderr)
            return 2
        steer = args[at + 1]
        del args[at : at + 2]
    if len(args) != 2 or steer not in pick.STEERS:
        print(USAGE, file=sys.stderr)
        return 2
    item_file, out = Path(args[0]), Path(args[1])
    name = os.environ.get("SHUTTLE_CHECKOUT")
    if not name or not (Path(name) / "shuttle" / "__main__.py").is_file():
        print("SHUTTLE_CHECKOUT must name a folder holding a Shuttle checkout", file=sys.stderr)
        return 2
    shuttle = Path(name).resolve()
    if os.path.lexists(out):
        print(f"output folder already exists: {out}", file=sys.stderr)
        return 2
    out.mkdir(parents=True)

    def launch(call):
        return shuttle_link.run(call, shuttle, out / "documents")

    try:
        run = pick.Pick(item_file, out, launch, steer, commit_of(HERE.parents[1]), commit_of(shuttle))
        outcome = run.go()
    except (ValueError, pick.Unsupported, OSError) as error:
        print(f"cannot run the item: {error}", file=sys.stderr)
        return 1
    for entry in outcome["runs"]:
        seen = entry["observed"]
        print(f"{entry['request_id']} {entry['phase']:5} {entry['name']!r}: {seen['ending']}, exit code {seen['exit_code']}")
    if outcome["judge"]:
        print(f"judge verdict: {outcome['judge']['verdict']}")
    print(f"ending: {outcome['ending']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
