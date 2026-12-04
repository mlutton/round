"""Which shape judges a document: a decision on values, with no disk and no environment."""

from collections.abc import Mapping
from typing import Any

KINDS = ("item", "outcome")
VERSIONS = {"item": (0, 1), "outcome": (0, 1)}
LATEST = {kind: max(versions) for kind, versions in VERSIONS.items()}


def shape_name(kind: str, document: Any) -> str:
    """The shape to judge `document` against, as `<kind>/<version>`.

    A document that says `<kind>/<n>` for a known version is judged against that version. Anything
    else (no `schema` field, another kind, an unknown version, a document that is not an object) is
    judged against the latest version, so the problem found is that `schema` is not the latest.
    """
    if kind not in VERSIONS:
        raise ValueError(f"unknown kind {kind!r}; the kinds are {list(KINDS)}")
    said = document.get("schema") if isinstance(document, Mapping) else None
    if isinstance(said, str):
        for version in VERSIONS[kind]:
            if said == f"{kind}/{version}":
                return said
    return f"{kind}/{LATEST[kind]}"
