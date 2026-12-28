"""Session evidence must match the registered local call and both marker clocks."""

import json

import pytest

from app.option_engine.config import Session
from app.option_engine.observation_store import digest
from tools.astra_forward_checkpoint import (
    DAY, ORIGINAL, ORIGINAL_ASSET, ORIGINAL_SHA, RULE, VERSION, chart_status, summarize,
)


OLD = dict(git_revision=ORIGINAL, source_sha256=ORIGINAL_SHA, git_dirty=False)
NEW = dict(git_revision="a" * 40, source_sha256="b" * 64, git_dirty=False)
ASSET = "/static/js/main.8d43aa10.js"


@pytest.mark.parametrize("symbol", RULE)
def test_compare_the_original_observation_to_actual_draws(symbol, tmp_path):
    s = Session(symbol, DAY)
    minute = 580
    end = s.at(minute)
    seen = end + 11_000
    token = s.study.segment + "|321"
    expiry = "2026-12-29" if symbol == "NIFTY" else "2026-12-31"
    event = dict(
        id=f"{VERSION}:{symbol}:{DAY}:{RULE[symbol]}",
        symbol=symbol,
        session=DAY,
        interval_minutes=5,
        rule_id=RULE[symbol],
        decision_ms=seen,
        valid_until_ms=seen + 60_000,
        evidence_cutoff_ms=end + 10_000,
        recovered_warmup=False,
        observation_only=True,
        instrument_key=token,
        expiry=expiry,
        contract_key=token + "|" + expiry,
        side="CE",
        strike=25200,
    )
    cut = dict(
        minute=minute, events=[event], reason="OBSERVED", evidence_cutoff_ms=end + 10_000, observed_ms=seen
    )
    cut["digest"] = digest(cut)
    now = end + 600_000
    batch = dict(
        symbol=symbol,
        session=DAY,
        status="ENABLED",
        observation_only=True,
        rules=[dict(id=RULE[symbol], symbols=[symbol], interval_minutes=5)],
        events=[event],
        as_of_ms=now,
    )
    result = summarize(s, now, batch, {"cuts": [cut]})
    assert result["state"] == "OBSERVED" and result["missing_ist"] == ["09:35"]
    assert result["expected"] == 2
    index = dict(
        time=end // 1000 - 60, draw_ms=seen + 7000, clicked=True, price_match=True, label="TEST BUY CE"
    )
    option = dict(index, draw_ms=seen + 61000, label="TEST BUY CE · past")
    check = dict(
        asset="/static/js/main.5e34be69.js",
        ok=True,
        timeframe="1m",
        event_id=event["id"],
        index=index,
        option=option,
    )
    row = dict(
        session=DAY,
        symbol=symbol,
        revision=ORIGINAL,
        at_ms=now,
        state="BOTH_PAST_OR_MIXED",
        event_id=event["id"],
        decision_ms=seen,
        contract_key=event["contract_key"],
        checked=check,
    )

    def visual(**changes):
        ready = dict(session=DAY, revision=ORIGINAL, at_ms=seen - 3000, state="READY")
        (tmp_path / "forward.ndjson").write_text(
            json.dumps(ready) + "\n" + json.dumps(dict(row, **changes)) + "\n{", encoding="utf-8"
        )
        status = chart_status(tmp_path, OLD, {symbol: result})
        assert status["unreadable"] == 1
        return result["events"][0]["paired_chart"]

    assert visual() == {"index": "FRESH", "option": "PAST"}
    for changes in [{"revision": "other"}, {"contract_key": "other"}, {"decision_ms": seen + 1}]:
        assert set(visual(**changes).values()) == {"UNVERIFIED"}
    assert visual(checked=dict(check, option=dict(option, price_match=False)))["option"] == "PRICE_MISMATCH"
    cut["reason"] = "NO_SETUP"
    assert summarize(s, now, batch, {"cuts": [cut]})["state"] == "EVIDENCE_MISMATCH"


@pytest.fixture
def installed(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    release = tmp_path / "AlphaForge/releases/20261228-astra-futures"
    release.mkdir(parents=True)
    ids = {"backend": "sha256:" + "1" * 64, "frontend": "sha256:" + "2" * 64}
    images = dict(images=ids, revision=NEW["git_revision"], fingerprint=NEW["source_sha256"])
    services = {
        k: dict(image_id=v, started=f"{DAY}T04:30:0{i}.996263036Z")
        for i, (k, v) in enumerate(ids.items())
    }
    after = dict(revision=NEW["git_revision"], asset=ASSET, services=services, time=DAY + "T10:00:22+05:30")
    for name, data in (("candidate", NEW), ("images", images), ("after", after)):
        (release / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")
    return release


def test_decision_and_render_cohorts_stay_separate(tmp_path, installed):
    s = Session("NIFTY", DAY)
    rows, symbols = [], {}
    for sym, minute in (("NIFTY", 595), ("SENSEX", 605)):
        seen = s.at(minute) + 11_000
        event = dict(id="call-" + sym, contract_key=sym + "|key", decision_ms=seen,
                     evidence_cutoff_ms=seen - 1000, valid_until_ms=seen + 60_000, side="CE")
        symbols[sym] = dict(api_matches_journal=True, invalid=0, events=[event])

    def append(rev, at, sym=None, asset=None):
        row = dict(session=DAY, revision=rev, at_ms=at, state="READY")
        if sym:
            event = symbols[sym]["events"][0]
            valid = at < event["valid_until_ms"]
            pane = dict(time=(event["evidence_cutoff_ms"] - 70000) // 1000, draw_ms=at, clicked=True,
                        price_match=True, label="TEST BUY CE" if valid else "TEST BUY CE · past")
            check = dict(ok=True, timeframe="1m", asset=asset, event_id=event["id"], index=pane, option=pane)
            row.update(symbol=sym, state="BOTH_FRESH" if valid else "BOTH_PAST_OR_MIXED", checked=check,
                       event_id=event["id"], decision_ms=event["decision_ms"], contract_key=event["contract_key"])
        rows.append(json.dumps(row))

    def report():
        (tmp_path / "forward.ndjson").write_text("\n".join(rows), encoding="utf-8")
        return chart_status(tmp_path, NEW, symbols)

    new = NEW["git_revision"]
    append(ORIGINAL, s.at(560))
    append(ORIGINAL, s.at(595) + 13000, "NIFTY", ORIGINAL_ASSET)
    assert not report()["ready"]
    append(new, s.at(600) + 32000)
    append(new, s.at(600) + 33000, "NIFTY", ASSET)
    append(new, s.at(605) + 14000, "SENSEX", ASSET)
    status = report()
    assert status["ready"] and status["checks"] == 2 and status["mismatched_build"] == 0
    assert status["cohorts"][ORIGINAL]["checks"] == 1
    assert status["decision_start_ms"] == s.at(600) + 996
    assert status["pair_start_ms"] == s.at(600) + 1996
    n, b = (symbols[k]["events"][0] for k in RULE)
    assert n["decision_revision"] == ORIGINAL and set(n["paired_chart"].values()) == {"FRESH"}
    assert set(n["paired_chart_by_revision"][new].values()) == {"PAST"}
    assert b["decision_revision"] == new and set(b["paired_chart"].values()) == {"FRESH"}
    # Reject new draws with the old bundle and stale owners appending after the switch.
    rows.pop()
    append(new, s.at(605) + 14000, "SENSEX", ORIGINAL_ASSET)
    append(ORIGINAL, s.at(605) + 17000, "SENSEX", ORIGINAL_ASSET)
    append("e" * 40, s.at(605) + 22000)
    assert report()["mismatched_build"] == 3
    assert set(b["paired_chart"].values()) == {"UNVERIFIED"}


@pytest.mark.parametrize("fault", ["dirty", "sha", "missing", "image", "asset", "revision", "clock"])
def test_unapproved_pair_never_ready(tmp_path, installed, fault):
    build = NEW.copy()
    receipt = installed / "after.json"
    proof = json.loads(receipt.read_text())
    if fault == "dirty":
        build["git_dirty"] = True
    elif fault == "sha":
        build["source_sha256"] = ORIGINAL_SHA
    elif fault == "image":
        proof["services"]["backend"]["image_id"] = "sha256:" + "0" * 64
    elif fault == "asset":
        proof["asset"] = ORIGINAL_ASSET
    elif fault == "revision":
        proof["revision"] = ORIGINAL
    elif fault == "clock":
        proof["time"] = DAY + "T09:31:02+05:30"
    if fault == "missing":
        receipt.unlink()
    else:
        receipt.write_text(json.dumps(proof))
    row = dict(session=DAY, at_ms=Session("NIFTY", DAY).at(605), revision=build["git_revision"], state="READY")
    (tmp_path / "forward.ndjson").write_text(json.dumps(row), encoding="utf-8")
    status = chart_status(tmp_path, build, {})
    assert not status["approved"] and not status["ready"] and status["mismatched_build"] == 1


def test_missing_data_is_never_a_quiet_session():
    s = Session("NIFTY", DAY)
    now = s.at(945)
    batch = dict(
        symbol=s.symbol,
        session=DAY,
        status="ENABLED",
        observation_only=True,
        rules=[dict(id=RULE[s.symbol], symbols=[s.symbol], interval_minutes=5)],
        events=[],
        as_of_ms=now,
    )
    r = summarize(s, now, batch, None)
    assert r["state"] == "NO_CHECKS" and r["expected"] == len(r["missing_ist"]) == 60
