"""Age out only registered, unmodified ASTRA research outputs in local dated folders.

Run with --register FOLDER_NAME after completing a study. The scheduler uses
--prune. No broker, application database, cache, audit or repository access.
"""
import argparse
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat

IST = timezone(timedelta(hours=5, minutes=30))
MAX_DAYS = 56
SCOPE = re.compile(r"astra-(?:history|live-study|forward)-(\d{8})")
SUFFIXES = {".json", ".jsonl", ".csv", ".html", ".zip", ".log", ".tmp", ".txt", ".md"}


def location(base, name):
    match = SCOPE.fullmatch(name)
    if not match:
        raise ValueError("Unrecognized study folder")
    day = datetime.strptime(match.group(1), "%Y%m%d").date()
    target = base / name
    if target.resolve() != target or not target.is_dir():
        raise ValueError("Unrecognized study location")
    return target, day + timedelta(days=MAX_DAYS)


def safe(root, path):
    if not path.is_relative_to(root) or ".." in path.parts or path.resolve() != path:
        return False
    cur = path
    while cur != root:
        if cur.is_symlink() or getattr(cur.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            return False
        cur = cur.parent
    return path.is_file() and path.suffix.lower() in SUFFIXES and path.stat().st_nlink == 1


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def register(base, name, today):
    root, due = location(base, name)
    if not due - timedelta(days=MAX_DAYS) <= today < due:
        raise ValueError("Study date outside retention window")
    folder = base / "astra-retention"
    folder.mkdir(exist_ok=True)
    if folder.resolve() != folder:
        raise ValueError("Invalid registry")
    files = {p.relative_to(root).as_posix(): digest(p) for p in root.rglob("*") if safe(root, p)}
    if not files:
        raise ValueError("Empty study")
    file = folder / (name + ".json")
    with file.open("x", encoding="utf-8") as out:
        json.dump(files, out, sort_keys=True)
    return dict(study=name, expires=due.isoformat(), registered=len(files))


def prune(base, today, apply=False):
    result = []
    folder = base / "astra-retention"
    if folder.resolve() != folder:
        raise ValueError("Invalid registry")
    for registry in folder.glob("astra-*.json"):
        if not SCOPE.fullmatch(registry.stem) or not safe(folder, registry):
            continue
        if not (base / registry.stem).is_dir():
            continue
        root, due = location(base, registry.stem)
        row = dict(study=root.name, expires=due.isoformat(), due=0, changed=0, removed=0)
        result.append(row)
        if today < due:
            continue
        for name, original in json.loads(registry.read_text(encoding="utf8")).items():
            p = root / name
            if not p.exists():
                continue
            if not safe(root, p) or digest(p) != original:
                row["changed"] += 1
                continue
            row["due"] += 1
            if apply:
                p.unlink()
                row["removed"] += 1
        if apply and not row["changed"]:
            registry.unlink()
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--register")
    mode.add_argument("--prune", action="store_true")
    args = p.parse_args()
    base = (Path(os.environ["LOCALAPPDATA"])/"AlphaForge").resolve(strict=True)
    today = datetime.now(IST).date()
    rows = register(base, args.register, today) if args.register else prune(base, today, args.prune)
    print(json.dumps(rows))
    if args.prune and any(row["changed"] for row in rows):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
