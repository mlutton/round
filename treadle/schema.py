"""The one parser: read a shape held as data and judge a document against it.

A shape is a JSON file under `treadle/data/`. This module holds no copy of any shape, so a second
program that reads the same file judges the same way. Judging looks at the form of a document
and never at what it means: it does not rewrite, complete or tidy anything.

A node of a shape has a `kind`:

- `text`: text that is not blank (`"blank_ok": true` lets it be empty).
- `word`: text that is one of `words`.
- `const`: exactly `value`.
- `integer`: a whole number, not smaller than `at_least` when that is given.
- `number`: a number greater than `above`, or not smaller than `at_least`.
- `bool`: true or false.
- `pattern`: text that matches the regular expression `pattern` in full; `expects` says in
  words what it should be.
- `json_object`: any JSON object.
- `list`: a list whose every item fits `items`; `non_empty` forbids an empty list;
  `first_absolute` asks that the first item be text that starts with a slash.
- `object`: an object with exactly the listed `fields` (each a node with a `name`), and
  optionally `rules`, each one of two forms:
  `{"when": {"field", "is"}, "require_not_blank": <field>}`: when the field has that value, the
  other field must be text that is not blank;
  `{"exactly_one_of": [<field>, ...]}`: of the fields named (two or more, each a field of the
  object, usually nullable), exactly one is not null. None set and two or more set are each a
  problem, and the problem names the fields. A named field that is absent counts as not set (its
  absence is reported on its own). A rule that names a field the object does not have is a fault
  of the shape and raises `ValueError`.
- `ref`: the node named in the shape's `defs`; the other keys of the node stay in force.

Any node may say `"nullable": true`, which also allows `null`. Every problem found is listed, in
the order of the shape, each naming the field.
"""

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

DATA = Path(__file__).parent / "data"


SHAPE_FILES = {
    "item": "item.json",
    "outcome": "outcome.json",
    "item/0": "item.json",
    "outcome/0": "outcome.json",
    "item/1": "item-1.json",
    "outcome/1": "outcome-1.json",
}


def load_schema(name: str) -> dict[str, Any]:
    """The shape named `item`, `outcome` (both version 0) or `item/1`, `outcome/1`, from its data file."""
    if name not in SHAPE_FILES:
        raise ValueError(f"unknown shape {name!r}; the shapes are {sorted(SHAPE_FILES)}")
    return json.loads((DATA / SHAPE_FILES[name]).read_text(encoding="utf-8"))


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for key, value in pairs:
        if key in found:
            raise ValueError(f"the key {key!r} is there twice")
        found[key] = value
    return found


def _no_constant(name: str) -> Any:
    raise ValueError(f"{name} is not JSON")


def _finite_float(text: str) -> float:
    value = float(text)
    if value in (float("inf"), float("-inf")):
        raise ValueError(f"{text} is too large to be a number")
    return value


def load_document(data: bytes) -> tuple[Any, str | None]:
    """A document's bytes read as JSON: (the value, None), or (None, why it cannot be read).

    The bytes must be UTF-8, no object may hold a key twice, NaN and Infinity are refused, and so is a
    number literal too large to hold (1e999).
    """
    try:
        value = json.loads(
            data.decode("utf-8"), object_pairs_hook=_no_duplicates, parse_constant=_no_constant, parse_float=_finite_float
        )
    except (ValueError, RecursionError) as error:
        return None, f"{type(error).__name__}: {error}"
    return value, None


def _resolve(spec: Mapping[str, Any], defs: Mapping[str, Any]) -> Mapping[str, Any]:
    if spec["kind"] != "ref":
        return spec
    return {**defs[spec["ref"]], **{k: v for k, v in spec.items() if k not in ("kind", "ref")}}


def _is_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check(value: object, node: Mapping[str, Any], where: str, defs: Mapping[str, Any], out: list[str]) -> None:
    spec = _resolve(node, defs)
    if value is None and spec.get("nullable"):
        return
    kind = spec["kind"]
    if kind == "text":
        if not isinstance(value, str):
            out.append(f"{where} must be text")
        elif not spec.get("blank_ok") and not value.strip():
            out.append(f"{where} must be text that is not blank")
    elif kind == "word":
        if not isinstance(value, str) or value not in spec["words"]:
            out.append(f"{where} must be one of {spec['words']}")
    elif kind == "const":
        if value != spec["value"] or type(value) is not type(spec["value"]):
            out.append(f"{where} must be exactly {json.dumps(spec['value'])}")
    elif kind == "integer":
        least = spec.get("at_least")
        if not _is_integer(value) or (least is not None and value < least):
            out.append(f"{where} must be a whole number" + (f" of {least} or more" if least is not None else ""))
    elif kind == "number":
        if "above" in spec:
            bad, said = value <= spec["above"] if _is_number(value) else True, f"greater than {spec['above']}"
        else:
            bad, said = value < spec["at_least"] if _is_number(value) else True, f"{spec['at_least']} or more"
        if bad:
            out.append(f"{where} must be a number {said}")
    elif kind == "bool":
        if not isinstance(value, bool):
            out.append(f"{where} must be true or false")
    elif kind == "pattern":
        if not isinstance(value, str) or re.fullmatch(spec["pattern"], value) is None:
            out.append(f"{where} must be {spec['expects']}")
    elif kind == "json_object":
        if not isinstance(value, dict):
            out.append(f"{where} must be an object")
    elif kind == "list":
        _check_list(value, spec, where, defs, out)
    elif kind == "object":
        _check_object(value, spec, where, defs, out)
    else:
        raise ValueError(f"the shape has an unknown kind {kind!r} at {where or 'the top'}")


def _check_list(value: object, spec: Mapping[str, Any], where: str, defs: Mapping[str, Any], out: list[str]) -> None:
    if not isinstance(value, list):
        out.append(f"{where} must be a list")
        return
    if spec.get("non_empty") and not value:
        out.append(f"{where} must not be empty")
    if spec.get("first_absolute") and value and not (isinstance(value[0], str) and value[0].startswith("/")):
        out.append(f"{where}[0] must be an absolute path")
    for number, item in enumerate(value):
        _check(item, spec["items"], f"{where}[{number}]", defs, out)


def _check_object(value: object, spec: Mapping[str, Any], where: str, defs: Mapping[str, Any], out: list[str]) -> None:
    if not isinstance(value, dict):
        out.append(f"{where or 'the document'} must be an object")
        return
    names = [field["name"] for field in spec["fields"]]
    prefix = f"{where}." if where else ""
    out.extend(f"{prefix}{name} is missing" for name in names if name not in value)
    out.extend(f"{prefix}{name} is not a field of it" for name in value if name not in names)
    for field in spec["fields"]:
        if field["name"] in value:
            _check(value[field["name"]], field, prefix + field["name"], defs, out)
    for rule in spec.get("rules", []):
        if "exactly_one_of" in rule:
            _check_exactly_one_of(value, rule["exactly_one_of"], names, prefix, where, out)
            continue
        trigger, needed = rule["when"], rule["require_not_blank"]
        if value.get(trigger["field"]) == trigger["is"] and needed in value:
            held = value[needed]
            if not (isinstance(held, str) and held.strip()):
                out.append(f"{prefix}{needed} must be text that is not blank when {trigger['field']} is {trigger['is']}")


def _check_exactly_one_of(
    value: Mapping[str, Any], listed: list[str], names: list[str], prefix: str, where: str, out: list[str]
) -> None:
    unknown = [name for name in listed if name not in names]
    here = where or "the top"
    if unknown:
        raise ValueError(f"the shape's exactly_one_of at {here} names {unknown}, which are not fields of the object")
    if len(listed) < 2:
        raise ValueError(f"the shape's exactly_one_of at {here} needs two or more fields, and has {listed}")
    listed_names = ", ".join(prefix + name for name in listed)
    held = [name for name in listed if value.get(name) is not None]
    if not held:
        out.append(f"exactly one of {listed_names} must be set, and none is")
    elif len(held) > 1:
        out.append(f"exactly one of {listed_names} must be set, and {', '.join(prefix + name for name in held)} are all set")


def judge(document: object, schema: Mapping[str, Any]) -> list[str]:
    """Every problem of a document against a shape, in the order of the shape; empty when it fits."""
    out: list[str] = []
    _check_object(document, {"fields": schema["fields"], "rules": schema.get("rules", [])}, "", schema.get("defs", {}), out)
    return out
