import fcntl
import json
import os
import tempfile
from contextlib import contextmanager

import yaml


@contextmanager
def locked(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(path.suffix + ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def read(path):
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, seen):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     delete=False) as temp:
        try:
            json.dump(seen, temp, indent=2, sort_keys=True)
            temp.write("\n")
            temp.flush()
            os.fsync(temp.fileno())
            os.replace(temp.name, path)
        finally:
            if os.path.exists(temp.name):
                os.unlink(temp.name)


def existing_note(output, source):
    for path in output.rglob("*.md"):
        try:
            with path.open(encoding="utf-8") as note:
                if note.readline().strip() != "---":
                    continue
                header = []
                for line in note:
                    if line.strip() == "---":
                        break
                    header.append(line)
                else:
                    continue
                fields = yaml.safe_load("".join(header))
        except (OSError, UnicodeError, yaml.YAMLError):
            continue
        if (isinstance(fields, dict) and fields.get("platform") == source.platform
                and str(fields.get("id")) == source.id):
            return path
    return None
