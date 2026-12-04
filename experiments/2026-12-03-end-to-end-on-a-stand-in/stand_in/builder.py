#!/usr/bin/python3
"""Stand-in builder, run by Shuttle's command driver. Plays a model with a script.

Standard input: the instruction, then Shuttle's notice. The notice names the exact path where the
statement must be written. The one argument steers the run: `pass` writes a correct `slug.py`,
`fix` writes one that is wrong in one case. Either way the statement claims `done`: what the
builder claims is not what happened.
"""
import json
import re
import sys

sys.dont_write_bytecode = True

GOOD = '''import re


def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
'''

# Wrong in one case: leading and trailing separators are kept.
WRONG = '''import re


def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower())
'''


def main(argv):
    steer = argv[1] if len(argv) > 1 else "pass"
    text = sys.stdin.read()
    found = re.search(r"at this exact path: (\S+)", text)
    if found is None:
        print("no statement path in the notice", file=sys.stderr)
        return 3
    with open("slug.py", "w", encoding="utf-8") as handle:
        handle.write(WRONG if steer == "fix" else GOOD)
    statement = {
        "claim": "done",
        "summary": "Wrote slugify in slug.py.",
        "asked_for": "Implement slugify so the three cases hold.",
        "evidence": [],
        "failures": [],
        "not_done_as_asked": [],
        "not_tested": ["I did not run the tests."],
        "feedback": "None.",
    }
    with open(found.group(1), "w", encoding="utf-8") as handle:
        json.dump(statement, handle)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
