"""Resolve the argument placeholder shared by item commands: a decision on values."""

from collections.abc import Sequence


def substitute_support(command: Sequence[str], support_path: str | None) -> list[str]:
    """Replace each literal {support} in arguments with `support_path`, the absolute support path.

    `support_path` is None when the item has no support folder; a command that asks for one then
    raises `ValueError`. Making the path absolute is the shell's (`treadle/shell/commands.py`).
    """
    if support_path is None:
        if any("{support}" in argument for argument in command[1:]):
            raise ValueError("{support} requires place.support")
        return list(command)
    return [command[0], *(argument.replace("{support}", support_path) for argument in command[1:])]
