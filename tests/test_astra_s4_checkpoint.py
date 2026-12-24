from datetime import datetime, timedelta
import json
from subprocess import TimeoutExpired
from types import SimpleNamespace

import pytest

from tools import astra_s4_checkpoint as task
from tools.astra_study_retention import prune

NOW = datetime(2026, 12, 29, 13, 53, 20, tzinfo=task.IST)
DAY = NOW.date().isoformat()


@pytest.fixture
def host(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    root = tmp_path.resolve() / "AlphaForge"
    root.mkdir()
    return root


def test_schedule_is_date_and_market_scoped(monkeypatch, host):
    monkeypatch.setattr(task, "observe", lambda *a: pytest.fail("unexpected docker invocation"))
    assert task.execute(DAY, "SENSEX", NOW)[1] == 2
    for delta in [-1, 78, 1440]:
        assert task.execute(DAY, "NIFTY", NOW+timedelta(minutes=delta))[1] == 2
    assert not list(host.iterdir())


def test_no_probe_writes_and_only_originals_expire(monkeypatch, host):
    data = dict(session=DAY, symbol="NIFTY", observation_only=True, version=task.VERSION,
                checked_ms=int(NOW.timestamp()*1000), status="MASTER_READY")
    def run(argv, **opts):
        assert argv[1:7] == ["exec", "alphaforge_backend", "python", "-B", "-m", "scripts.astra_s4_forward"]
        assert opts["timeout"] < 60 and opts["capture_output"]
        return SimpleNamespace(stdout=json.dumps(data))
    monkeypatch.setattr(task.subprocess, "run", run)
    assert task.execute(DAY, "NIFTY", NOW, True) == ("MASTER_READY", 0)
    assert not list(host.iterdir())
    assert task.execute(DAY, "NIFTY", NOW) == ("MASTER_READY", 0)
    with pytest.raises(FileExistsError):
        task.execute(DAY, "NIFTY", NOW)
    file = next(host.glob("*/s4/*.json"))
    assert json.loads(file.read_text()) == data
    file.write_text("user edit")
    assert task.execute(DAY, "NIFTY", NOW+timedelta(minutes=1)) == ("CLOCK_MISMATCH", 2)
    data["symbol"] = "SENSEX"
    assert task.execute(DAY, "NIFTY", NOW+timedelta(minutes=2)) == ("CHECK_FAILED", 2)
    assert prune(host, NOW.date()+timedelta(days=55), True)[0]["removed"] == 0
    row = prune(host, NOW.date()+timedelta(days=56), True)[0]
    assert row["removed"] == 2 and row["changed"] == 1 and file.exists()


def test_fault_marker_has_no_command_output(monkeypatch, host):
    def run(*args, **kwargs):
        raise TimeoutExpired("do not publish", 30)
    monkeypatch.setattr(task.subprocess, "run", run)
    assert task.execute("2026-12-31", "SENSEX", NOW+timedelta(days=2)) == ("CHECK_FAILED", 2)
    file = next(host.glob("*/s4/*.json"))
    assert "do not publish" not in file.read_text() and "TimeoutExpired" in file.read_text()
