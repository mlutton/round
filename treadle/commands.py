"""Resolve the argument placeholder shared by item commands."""

from collections.abc import Sequence
from pathlib import Path


def substitute_support(
    command: Sequence[str], item_file: Path, support: str | None
) -> list[str]:
    """Replace each literal {support} in arguments with the absolute support path."""
    if support is None:
        if any("{support}" in argument for argument in command[1:]):
            raise ValueError("{support} requires place.support")
        return list(command)
    path = str((item_file.parent / support).resolve())
    return [command[0], *(argument.replace("{support}", path) for argument in command[1:])]
