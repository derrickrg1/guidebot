"""Nightly backup of AskNick's state to a folder outside OneDrive.

OneDrive syncing a live SQLite or Chroma file can leave a broken copy, and the index already broke once
(2026-11-12). So every night:

* Snapshot (one folder a day, last KEEP kept): data/ (minus the regenerable search_eval), verified/ (the
  approvals, git-ignored), overlays/, revo_overlays.json and the search index db/. SQLite files go through
  SQLite's own backup API, which gives a consistent copy while the server has them open, and each copy is
  integrity-checked.
* Mirror: docs/, agency/ and archive/ (big PDFs that rarely change) are copied once and updated when a file
  changes. Nothing is ever deleted from the mirror.

Destination: GUIDEBOT_BACKUP_DIR, else D:\\Backups\\AskNick (a separate drive here), else
%LOCALAPPDATA%\\guidebot\\backups.

Restore: stop the server (kill the python -m guidebot.server process AND end the "Guidebot server" task so the
loop doesn't bring it back), copy the snapshot's folders over the repo's, start the task again.

    python -m tools.backup            # run it
    python -m tools.backup --keep 30  # keep more days
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEEP = 14
SNAPSHOT = ["data", "verified", "overlays", "revo_overlays.json", "db"]
MIRROR = ["docs", "agency", "archive"]
SKIP = {"search_eval", "__pycache__", ".pytest_cache"}
SQLITE_EXT = {".db", ".sqlite", ".sqlite3"}


def default_dest() -> Path:
    env = os.environ.get("GUIDEBOT_BACKUP_DIR")
    if env:
        return Path(env)
    if Path("D:/").exists():
        return Path("D:/Backups/AskNick")
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "guidebot" / "backups"


def _is_sqlite(p: Path) -> bool:
    if p.suffix.lower() not in SQLITE_EXT:
        return False
    with open(p, "rb") as f:
        return f.read(16) == b"SQLite format 3\x00"


def _copy_sqlite(src: Path, dst: Path) -> str:
    """Consistent copy of a live database, then an integrity check of the copy."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    s = sqlite3.connect(f"file:{src.as_posix()}?mode=ro", uri=True, timeout=30)
    d = sqlite3.connect(dst)
    try:
        s.backup(d)
        return d.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        d.close()
        s.close()


def _walk(src: Path):
    if src.is_file():
        yield src
        return
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = [d for d in dirnames if d not in SKIP]
        for name in filenames:
            yield Path(dirpath) / name


def snapshot(root: Path, dest: Path, day: str) -> dict:
    final = dest / day
    tmp = dest / f".{day}.partial"
    if tmp.exists():
        shutil.rmtree(tmp)
    files = size = 0
    bad = []
    for item in SNAPSHOT:
        src = root / item
        if not src.exists():
            continue
        for f in _walk(src):
            rel = f.relative_to(root)
            # SQLite side files are folded into the backup API copy.
            if f.name.endswith(("-wal", "-shm", "-journal")):
                continue
            out = tmp / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            if _is_sqlite(f):
                result = _copy_sqlite(f, out)
                if result != "ok":
                    bad.append(f"{rel}: {result}")
            else:
                shutil.copy2(f, out)
            files += 1
            size += out.stat().st_size
    info = {"day": day, "files": files, "bytes": size, "sqlite_problems": bad,
            "made": dt.datetime.now().isoformat(timespec="seconds")}
    (tmp / "backup.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    if final.exists():
        shutil.rmtree(final)
    tmp.rename(final)
    return info


def mirror(root: Path, dest: Path) -> dict:
    out_root = dest / "mirror"
    copied = 0
    for item in MIRROR:
        src = root / item
        if not src.exists():
            continue
        for f in _walk(src):
            out = out_root / f.relative_to(root)
            st = f.stat()
            if out.exists():
                o = out.stat()
                if o.st_size == st.st_size and int(o.st_mtime) == int(st.st_mtime):
                    continue
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, out)
            copied += 1
    return {"mirror_copied": copied}


def prune(dest: Path, keep: int) -> list[str]:
    days = sorted(p.name for p in dest.iterdir()
                  if p.is_dir() and len(p.name) == 10 and p.name[4] == "-" and p.name[:4].isdigit())
    gone = days[:-keep] if keep > 0 else []
    for d in gone:
        shutil.rmtree(dest / d)
    return gone


def run(root: Path = ROOT, dest: Path | None = None, keep: int = KEEP, day: str | None = None) -> dict:
    dest = dest or default_dest()
    if "onedrive" in str(dest.resolve()).lower():
        raise SystemExit(f"Backup folder {dest} is inside OneDrive, which is the thing this avoids.")
    dest.mkdir(parents=True, exist_ok=True)
    day = day or dt.date.today().isoformat()
    info = snapshot(root, dest, day)
    info.update(mirror(root, dest))
    info["pruned"] = prune(dest, keep)
    info["dest"] = str(dest)
    return info


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dest", type=Path)
    ap.add_argument("--keep", type=int, default=KEEP)
    a = ap.parse_args()
    info = run(dest=a.dest, keep=a.keep)
    mb = info["bytes"] / 1e6
    print(f"Backed up {info['files']} files ({mb:.0f} MB) to {info['dest']}\\{info['day']}; "
          f"mirror copied {info['mirror_copied']}; pruned {len(info['pruned'])}")
    if info["sqlite_problems"]:
        print("SQLite problems:", *info["sqlite_problems"], sep="\n  ")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
