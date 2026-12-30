from datetime import date, timedelta
import json

import pytest

from tools.astra_study_retention import location, prune, register

START = date(2026, 12, 24)
DUE = date(2027, 2, 18)
NAME = "astra-history-20261224"


def test_only_unchanged_registered_study_files_can_expire(tmp_path):
    base = tmp_path.resolve()
    folder = base / NAME
    child = folder / "support"
    child.mkdir(parents=True)
    raw = child / "dated.json"
    raw.write_text("sample")
    other = folder / "edited.csv"
    other.write_text("original")
    tool = folder / "verify.py"
    tool.write_text("program")
    assert register(base, NAME, START)["registered"] == 2
    with pytest.raises(FileExistsError):
        register(base, NAME, START)
    unrelated = folder / "later.csv"
    unrelated.write_text("outside manifest")
    other.write_text("changed")
    assert prune(base, DUE-timedelta(days=1), True)[0]["due"] == 0
    assert prune(base, DUE)[0]["due"] == 1 and raw.exists()
    result = prune(base, DUE, True)[0]
    assert result["removed"] == result["changed"] == 1 and not raw.exists()
    assert other.exists() and unrelated.exists() and tool.exists()
    assert prune(base, DUE, True)[0]["removed"] == 0


def test_outside_paths_and_wrong_dates_are_excluded(tmp_path):
    base = tmp_path.resolve()
    (base / NAME).mkdir()
    item = base / NAME / "signals.csv"
    item.write_text("results")
    keep = base / "unrelated.csv"
    keep.write_text("results")
    for name in ["astra-checkpoints", "..", "astra-history-20260230", "astra-history-20261224/../"]:
        with pytest.raises(ValueError):
            location(base, name)
    for day in [DUE, START-timedelta(days=1)]:
        with pytest.raises(ValueError):
            register(base, NAME, day)
    register(base, NAME, START)
    registry = base / "astra-retention" / (NAME+".json")
    files = json.loads(registry.read_text())
    files["../unrelated.csv"] = files["signals.csv"]
    registry.write_text(json.dumps(files))
    assert prune(base, DUE, True)[0]["changed"] == 1
    assert keep.exists() and not item.exists()
