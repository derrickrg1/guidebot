import sqlite3

import pytest

from tools import backup


def _repo(root):
    (root / "data" / "search_eval").mkdir(parents=True)
    (root / "data" / "search_eval" / "big.json").write_text("x")
    con = sqlite3.connect(root / "data" / "chats.db")
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("create table t (v text)")
    con.execute("insert into t values ('kept')")
    con.commit()
    (root / "verified").mkdir()
    (root / "verified" / "abc.json").write_text('{"status": "approved"}')
    (root / "docs" / "FHA Standard").mkdir(parents=True)
    (root / "docs" / "FHA Standard" / "sheet.pdf").write_bytes(b"%PDF one")
    return con  # left open, like the server's


def test_snapshot_mirror_and_prune(tmp_path):
    root, dest = tmp_path / "repo", tmp_path / "out"
    root.mkdir()
    con = _repo(root)
    info = backup.run(root, dest, keep=2, day="2026-11-20")
    snap = dest / "2026-11-20"
    copy = sqlite3.connect(snap / "data" / "chats.db")
    assert copy.execute("select v from t").fetchall() == [("kept",)]
    copy.close()
    assert (snap / "verified" / "abc.json").exists()
    assert not (snap / "data" / "search_eval").exists()
    assert (dest / "mirror" / "docs" / "FHA Standard" / "sheet.pdf").read_bytes() == b"%PDF one"
    assert info["sqlite_problems"] == []

    # A doc removed from the repo stays in the mirror; old days are pruned.
    (root / "docs" / "FHA Standard" / "sheet.pdf").unlink()
    backup.run(root, dest, keep=2, day="2026-11-21")
    info = backup.run(root, dest, keep=2, day="2026-11-22")
    assert info["pruned"] == ["2026-11-20"]
    assert (dest / "mirror" / "docs" / "FHA Standard" / "sheet.pdf").exists()
    assert sorted(p.name for p in dest.iterdir()) == ["2026-11-21", "2026-11-22", "mirror"]
    con.close()


def test_refuses_onedrive(tmp_path):
    with pytest.raises(SystemExit):
        backup.run(tmp_path, tmp_path / "OneDrive" / "b")
