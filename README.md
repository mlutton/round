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

- `treadle/data/item.json` and `treadle/data/outcome.json`: the two shapes, held as data.
- `treadle/schema.py`: the one parser that reads those files and judges a document against one.
- `treadle/shuttle.py`: the one module that builds Shuttle requests and reads Shuttle's records. It reads record version 12 and writes input version 1, checks every kept file against the hash in its record, and raises one error, `RecordRefused`, for a record that is not JSON, an unknown version or a hash that does not match.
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
