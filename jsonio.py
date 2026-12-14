"""The JSON files the pipeline keeps (caches, registries, ids): read strictly, written atomically.

A file that is missing gives the default. A file that is there but can't be read as JSON (cut
short by a killed run) raises: treating it as empty would refetch every list or give every
rider a new id, and the next commit would keep that. Writes go to a temp file next to the
target, then os.replace, so a killed run leaves the old file whole. Names ending in .gz are
gzip (harvest.py).
"""
import gzip
import json
import os


def _open(path, mode, gz):
    if gz:
        return gzip.open(path, mode + "t", encoding="utf-8", compresslevel=9)
    return open(path, mode, encoding="utf-8")


def load(path, default=None):
    """The file's JSON, or default when there is no such file."""
    try:
        with _open(path, "r", path.endswith(".gz")) as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def write(path, text):
    """Write text to path atomically (temp file, then os.replace)."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with _open(tmp, "w", path.endswith(".gz")) as f:
        f.write(text)
    os.replace(tmp, path)


def dump(path, obj, end="", **kw):
    """json.dumps(obj, **kw) + end, written atomically. kw is each file's own formatting."""
    write(path, json.dumps(obj, **kw) + end)
