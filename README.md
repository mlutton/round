# treadle

One item in, one run, one outcome out.

An item is a written piece of work: what is asked, the place it is done in, the
steps, and the checks. A run does the item once and writes an outcome that keeps
what was observed apart from what was claimed. Treadle is a caller of
Shuttle: it hands each step to Shuttle and
reads what comes back. One trip through Treadle for one item is called a pick.

This is early. Nothing here is stable: the shape of an item and of an outcome is
version 0 and will change.

## What is here

- `treadle/data/item-1.json` and `treadle/data/outcome-1.json`: the two shapes at version 1, held as data. A step is a command or a role's work; a place is exactly one of a fixture, a repository with a starting commit, or an earlier outcome. `item.json` and `outcome.json` are version 0, kept for the code that still reads them.
- `treadle/core/shapes.py`: which version judges a document (by its `schema` field; the latest when it says nothing known).
- `treadle/schema.py`: the one parser that reads those files and judges a document against one.
- A command that says whether a file has the shape:

```
python3 -m treadle validate item|outcome <file>
```

It prints `valid` and exits 0 when the file has the shape, prints one line per
problem and exits 1 when it does not, and exits 2 when the file cannot be read as JSON.

Python 3.11 or later, standard library only. Tests:

```
python3 -m unittest discover -s tests/by_value
```

Make a fresh Git place from an item's fixture and print its base commit:

```
python3 -m treadle place <item file> <folder>
```

The destination folder must not exist. The example items and fixtures are in
`samples/`.
