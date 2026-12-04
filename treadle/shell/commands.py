"""Resolve the argument placeholder shared by item commands: the disk part."""

from collections.abc import Sequence
from pathlib import Path

from treadle.core import commands as core


def substitute_support(
    command: Sequence[str], item_file: Path, support: str | None
) -> list[str]:
    """Replace each literal {support} in arguments with the absolute support path."""
    path = None if support is None else str((item_file.parent / support).resolve())
    return core.substitute_support(command, path)
