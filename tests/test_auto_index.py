import time

from guidebot import auto_index


def test_approvals_in_a_row_index_once(monkeypatch):
    runs = []
    monkeypatch.setattr(auto_index, "job", lambda log: (runs.append(1), log("Indexed 2 docs")))
    auto_index.schedule("FHA Standard: a.pdf", delay=0.3)
    time.sleep(0.15)
    st = auto_index.schedule("VA IRRRL: b.pdf", delay=0.3)        # restarts the timer
    assert st["pending"] == ["FHA Standard: a.pdf", "VA IRRRL: b.pdf"]
    time.sleep(0.2)
    assert runs == []                                             # 0.35 s after the first, but only 0.2 after the last
    time.sleep(0.3)
    assert runs == [1]
    st = auto_index.status()
    assert st["pending"] == [] and st["last"]["docs"] == ["FHA Standard: a.pdf", "VA IRRRL: b.pdf"]
    assert st["last"]["log"] == ["Indexed 2 docs"] and st["last"]["error"] is None


def test_a_failed_run_is_reported(monkeypatch):
    def boom(log):
        raise RuntimeError("index busy")
    monkeypatch.setattr(auto_index, "job", boom)
    auto_index.schedule("x", delay=0.05)
    time.sleep(0.3)
    assert auto_index.status()["last"]["error"] == "index busy" and not auto_index.status()["running"]
