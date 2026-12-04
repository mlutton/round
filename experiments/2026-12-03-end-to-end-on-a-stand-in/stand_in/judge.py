#!/usr/bin/python3
"""Stand-in judge, run by Shuttle's command driver. Plays a model with a script.

Standard input: the instruction (with the check results Treadle observed), then Shuttle's
notice. It reads the lines `- <name>: exit code <n>`; any non-zero exit code is a fix. It writes
its verdict as the first line of the statement's summary and changes nothing in the place.
"""
import json
import re
import sys

sys.dont_write_bytecode = True


def main():
    text = sys.stdin.read()
    found = re.search(r"at this exact path: (\S+)", text)
    if found is None:
        print("no statement path in the notice", file=sys.stderr)
        return 3
    results = re.findall(r"^- (.+): exit code (-?\d+)$", text, flags=re.MULTILINE)
    failed = [name for name, code in results if code != "0"]
    verdict = "fix" if failed or not results else "pass"
    statement = {
        "claim": "done",
        "summary": f"VERDICT: {verdict}\nRead {len(results)} check result(s); {len(failed)} failed.",
        "asked_for": "Judge whether the work meets the ask.",
        "evidence": [],
        "failures": [],
        "not_done_as_asked": [f"The check '{name}' did not pass." for name in failed],
        "not_tested": [],
        "feedback": "None.",
    }
    with open(found.group(1), "w", encoding="utf-8") as handle:
        json.dump(statement, handle)
    return 0


if __name__ == "__main__":
    sys.exit(main())
