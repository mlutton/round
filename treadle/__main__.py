"""The Treadle command line."""

import subprocess
import sys
from pathlib import Path

from treadle import place
from treadle.shell import schema
from treadle.core import shapes

USAGE = (
    "usage: python3 -m treadle validate item|outcome <file>\n"
    "       python3 -m treadle place <item file> <folder>"
)


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[0] == "place":
        try:
            commit = place.make_place(Path(argv[1]), Path(argv[2]))
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            print(f"cannot make place: {error}", file=sys.stderr)
            return 1
        print(commit)
        return 0

    if len(argv) != 3 or argv[0] != "validate" or argv[1] not in shapes.KINDS:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        data = open(argv[2], "rb").read()
    except OSError as error:
        print(f"cannot read {argv[2]}: {error.strerror or error}", file=sys.stderr)
        return 2
    document, problem = schema.load_document(data)
    if problem is not None:
        print(f"cannot read {argv[2]} as JSON: {problem}", file=sys.stderr)
        return 2
    problems = schema.judge(document, schema.load_schema(shapes.shape_name(argv[1], document)))
    if problems:
        for line in problems:
            print(line)
        return 1
    print("valid")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
