"""The command line: `python3 -m round validate item|outcome <file>`."""

import sys

from round import schema

USAGE = "usage: python3 -m round validate item|outcome <file>"


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[0] != "validate" or argv[1] not in schema.NAMES:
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
    problems = schema.judge(document, schema.load_schema(argv[1]))
    if problems:
        for line in problems:
            print(line)
        return 1
    print("valid")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
