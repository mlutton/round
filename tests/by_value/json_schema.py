"""Judge a value against the part of JSON Schema (draft 2020-12) that Shuttle's published shapes use.

For tests only. A keyword it does not know raises `UnknownKeyword`, wherever it is in the schema,
so a newer shape is never passed by skipping what it says.
"""

import re

ANNOTATIONS = {"$schema", "title", "description", "$defs"}  # and every `x-` keyword
ONE_SCHEMA = {"items", "additionalProperties", "propertyNames", "not", "if", "then", "else"}
PLAIN = {"$ref", "type", "const", "enum", "pattern", "minLength", "maxLength", "minimum", "maximum", "minItems", "maxItems", "required", "dependentRequired"}
TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


class UnknownKeyword(Exception):
    pass


def check_keywords(schema) -> None:
    if isinstance(schema, bool):
        return
    for key, value in schema.items():
        if key in ("properties", "$defs"):
            for inner in value.values():
                check_keywords(inner)
        elif key in ONE_SCHEMA:
            check_keywords(value)
        elif key == "oneOf":
            for inner in value:
                check_keywords(inner)
        elif key not in PLAIN and key not in ANNOTATIONS and not key.startswith("x-"):
            raise UnknownKeyword(key)


def problems(value, schema: dict) -> list[str]:
    """What is wrong with `value` by `schema`; an empty list when it fits."""
    check_keywords(schema)
    return list(_judge(value, schema, schema, "$"))


def _is(value, name: str) -> bool:
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, TYPES[name])


def _same(a, b) -> bool:
    return a == b and isinstance(a, bool) == isinstance(b, bool)


def _fits(value, schema, root) -> bool:
    return next(_judge(value, schema, root, "$"), None) is None


def _judge(value, schema, root, at: str):
    if isinstance(schema, bool):
        if not schema:
            yield f"{at}: not allowed"
        return
    if "$ref" in schema:
        prefix = "#/$defs/"
        if not schema["$ref"].startswith(prefix):
            raise UnknownKeyword(schema["$ref"])
        yield from _judge(value, root["$defs"][schema["$ref"][len(prefix) :]], root, at)
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_is(value, name) for name in names):
            yield f"{at}: not of type {schema['type']}"
    if "const" in schema and not _same(value, schema["const"]):
        yield f"{at}: not {schema['const']!r}"
    if "enum" in schema and not any(_same(value, word) for word in schema["enum"]):
        yield f"{at}: not one of {schema['enum']}"
    if "not" in schema and _fits(value, schema["not"], root):
        yield f"{at}: fits what it must not"
    if "oneOf" in schema:
        count = sum(_fits(value, inner, root) for inner in schema["oneOf"])
        if count != 1:
            yield f"{at}: fits {count} of the alternatives, not one"
    if "if" in schema:
        branch = "then" if _fits(value, schema["if"], root) else "else"
        if branch in schema:
            yield from _judge(value, schema[branch], root, at)
    if isinstance(value, str):
        if "pattern" in schema:
            pattern = schema["pattern"]
            if pattern.endswith("$"):
                pattern = pattern[:-1] + r"\Z"  # Python's `$` also matches before a last newline
            if not re.search(pattern, value):
                yield f"{at}: does not match {schema['pattern']}"
        if len(value) < schema.get("minLength", 0) or len(value) > schema.get("maxLength", len(value)):
            yield f"{at}: wrong length"
    if _is(value, "number"):
        if value < schema.get("minimum", value) or value > schema.get("maximum", value):
            yield f"{at}: out of range"
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", len(value)):
            yield f"{at}: wrong number of items"
        if "items" in schema:
            for number, item in enumerate(value):
                yield from _judge(item, schema["items"], root, f"{at}[{number}]")
    if isinstance(value, dict):
        for name in schema.get("required", []):
            if name not in value:
                yield f"{at}: no {name}"
        for name, needed in schema.get("dependentRequired", {}).items():
            if name in value:
                for other in needed:
                    if other not in value:
                        yield f"{at}: {name} without {other}"
        known = schema.get("properties", {})
        for name, item in value.items():
            if "propertyNames" in schema:
                yield from _judge(name, schema["propertyNames"], root, f"{at} name {name!r}")
            if name in known:
                yield from _judge(item, known[name], root, f"{at}.{name}")
            elif "additionalProperties" in schema:
                yield from _judge(item, schema["additionalProperties"], root, f"{at}.{name}")
