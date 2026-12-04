"""Make a place from an item's fixture."""

import os
import shutil
import subprocess
from pathlib import Path

from treadle.shell import schema


def make_place(item_file: Path, folder: Path) -> str:
    """Copy the fixture into a fresh folder and return its base commit."""
    if os.path.lexists(folder):
        raise FileExistsError(f"place already exists: {folder}")
    item, problem = schema.load_document(item_file.read_bytes())
    if problem is None:
        problem = "\n".join(schema.judge(item, schema.load_schema("item")))
    if problem:
        raise ValueError(problem)

    fixture = (item_file.parent / item["place"]["fixture"]).resolve()
    if not fixture.is_dir():
        raise ValueError(f"fixture is not a folder: {fixture}")
    if folder.resolve().is_relative_to(fixture):
        raise ValueError("place must be outside the fixture")

    folder.mkdir()
    shutil.copytree(fixture, folder, symlinks=True, dirs_exist_ok=True)

    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_ATTR_NOSYSTEM="1",
        GIT_AUTHOR_NAME="treadle",
        GIT_AUTHOR_EMAIL="treadle@invalid",
        GIT_AUTHOR_DATE="2000-01-01T00:00:00Z",
        GIT_COMMITTER_NAME="treadle",
        GIT_COMMITTER_EMAIL="treadle@invalid",
        GIT_COMMITTER_DATE="2000-01-01T00:00:00Z",
    )

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-c", "core.hooksPath=/dev/null", *args],
            cwd=folder,
            env=env,
            check=True,
            stdout=subprocess.PIPE,
            text=True,
        ).stdout.strip()

    git("init", "--quiet", "--template=", "--object-format=sha1", "--initial-branch=main")
    git("-c", "core.fileMode=true", "add", "--force", "--all")
    git("commit", "--quiet", "--allow-empty", "-m", "base")
    return git("rev-parse", "HEAD")
