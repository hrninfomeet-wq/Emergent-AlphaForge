"""One passive local check. Run python -B tools/astra_forward_checkpoint.py [2026-12-28]."""

from collections import Counter
from datetime import datetime
from hashlib import sha256
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlencode

from pymongo import MongoClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.option_engine.config import GRACE_MS, IST, MINUTE, Session

DAY = "2026-12-28"
RULE = {"NIFTY": "failed", "SENSEX": "retest"}
VERSION = "forward-setups-v1"
SLOTS = range(575, 871, 5)  # 09:35 through 14:30 IST, inclusive
ORIGINAL = "67f06d286a4867e52a6f55d803a1fcb3da7201dc"
ORIGINAL_SHA = "88850b0c99a529f4b3d9cb7abf6d4a747e7d1c0e5c8f28095b4bfb416c34ef62"
ORIGINAL_ASSET = "/static/js/main.5e34be69.js"


def get(path):
    conn = HTTPConnection("127.0.0.1", 8001, timeout=4)
    try:
        conn.request("GET", "/api/" + path, headers={"Cache-Control": "no-store"})
        response = conn.getresponse()
        if response.status == 200:
            data = json.loads(response.read(500_000))
            if isinstance(data, dict):
                return data
    except Exception:
        pass  # Never include exception text or an unfiltered HTTP response.
    finally:
        conn.close()
    return {}


def hm(m):
    return f"{m // 60:02}:{m % 60:02}"


def summarize(s, now, batch, journal):
    """Only finished decision windows count as missing. Stop expecting cuts after a call."""
    rule = RULE[s.symbol]
    identity = f"{VERSION}:{s.symbol}:{s.day}"
    enabled = batch.get("status") == "ENABLED"
    rules = batch.get("rules") or []
    match = (
        len(rules) == 1
        and rules[0]["id"] == rule
        and rules[0]["interval_minutes"] == 5
        and rules[0]["symbols"] == [s.symbol]
    )
    api_ok = (
        match
        and batch.get("symbol") == s.symbol
        and batch.get("session") == s.day
        and batch.get("observation_only") is True
        and batch.get("as_of_ms") == now
    )
    rows, calls = [], []
    bad = 0
    for field in ("checks", "cuts"):
        for row in (journal or {}).get(field, []):
            observed = row["observed_ms"]
            if observed > now:
                continue
            m, events = row["minute"], row["events"]
            raw = {k: v for k, v in row.items() if k != "digest"}
            digest = sha256(
                json.dumps(raw, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
            ).hexdigest()
            if not (
                m in SLOTS
                and row.get("digest") == digest
                and row["evidence_cutoff_ms"] == s.at(m) + GRACE_MS
                and s.at(m) + GRACE_MS + 250 <= observed < s.at(m) + 20_000
                and (field == "cuts") == (row["reason"] == "OBSERVED") == bool(events)
            ):
                bad += 1
                continue
            if events:
                e = events[0]
                if not (
                    len(events) == 1
                    and e["id"] == identity + ":" + rule
                    and e["rule_id"] == rule
                    and e["session"] == s.day
                    and e["symbol"] == s.symbol
                    and e["observation_only"] is True
                    and e["interval_minutes"] == 5
                    and e["decision_ms"] == observed
                    and e["evidence_cutoff_ms"] == row["evidence_cutoff_ms"]
                    and e["contract_key"] == e["instrument_key"] + "|" + e["expiry"]
                ):
                    bad += 1
                    continue
                calls.append(e)
            rows.append(row)

    seen = {r["minute"] for r in rows}
    last = min((r["minute"] for r in rows if r["events"]), default=SLOTS[-1])
    due = {m for m in SLOTS if m <= last and s.at(m) + 20_000 <= now}
    missing = sorted(due - seen)
    stale = bool(missing and max(due) in missing and not calls)
    bad += len(rows) - len(seen) + sum(m > last for m in seen)
    reasons = Counter(r["reason"] for r in rows)
    unavailable = len(rows) - reasons["NO_SETUP"] - reasons["OBSERVED"]
    agrees = api_ok and batch.get("events") == calls and len(calls) <= 1
    if not batch:
        state = "API_UNAVAILABLE"
    elif not enabled:
        state = "DISABLED"
    elif bad or not agrees:
        state = "EVIDENCE_MISMATCH"
    elif calls:
        state = "OBSERVED"
    elif not due and not rows:
        state = "NOT_DUE"
    elif stale:
        state = "STALE" if seen else "NO_CHECKS"
    elif unavailable or missing:
        state = "INCOMPLETE"
    else:
        state = "NO_SETUP"
    fields = (
        "id",
        "contract_key",
        "instrument_key",
        "expiry",
        "strike",
        "side",
        "evidence_cutoff_ms",
        "decision_ms",
        "valid_until_ms",
        "recovered_warmup",
    )
    window = (
        "COMPLETE"
        if calls
        else (
            "BEFORE_FIRST_CUT"
            if now < s.at(SLOTS[0]) + 10_250
            else "AFTER_LAST_CUT" if now >= s.at(SLOTS[-1]) + 20_000 else "ELIGIBLE"
        )
    )
    return dict(
        state=state,
        window=window,
        enabled=enabled if batch else None,
        rule=rule,
        rule_match=match,
        journal_present=journal is not None,
        api_matches_journal=agrees,
        invalid=bad,
        expected=len(due),
        seen=len(due & seen),
        checks=len(rows) - len(calls),
        cuts=len(calls),
        reasons=dict(reasons),
        unavailable=unavailable,
        stale=stale,
        missing_ist=list(map(hm, missing)),
        last_seen_ist=hm(max(seen)) if seen else None,
        events=[
            dict(
                {k: e[k] for k in fields},
                decision_ist=datetime.fromtimestamp(e["decision_ms"] / 1000, IST).isoformat(
                    timespec="milliseconds"
                ),
                past=now >= e["valid_until_ms"],
            )
            for e in calls
        ],
    )


def check(db, s, now):
    path = "option-engine/lab/experiments?" + urlencode(dict(symbol=s.symbol, session=s.day, as_of_ms=now))
    batch = get(path)
    journal = db.astra_forward_setups.find_one(
        dict(
            _id=f"{VERSION}:{s.symbol}:{s.day}",
            symbol=s.symbol,
            session=s.day,
            version=VERSION,
            observation_only=True,
        ),
        {"checks": 1, "cuts": 1},
        max_time_ms=1500,
    )
    result = summarize(s, now, batch, journal)
    if now >= s.at(945) and result["api_matches_journal"] and result["enabled"] and not result["invalid"]:
        try:
            if __package__:
                from .astra_forward_score import read
            else:
                from astra_forward_score import read
            # A regular file cannot contain supplemental history. Use the local warehouse alone.
            scored = read(db, s, Path(__file__).resolve())
            if [c["id"] for c in scored["calls"]] != [e["id"] for e in result["events"]]:
                raise ValueError()
            result["simulation_paise"] = scored
        except Exception:
            result["simulation_paise"] = {"status": "SCORE_UNAVAILABLE"}
    return result


def _chart_builds(build):
    """Only a verified installed pair may extend the original session's allowlist."""
    original = {ORIGINAL: ORIGINAL_ASSET}
    if build.get("git_dirty") is not False:
        return {}, None, None
    if build.get("git_revision") == ORIGINAL and build.get("source_sha256") == ORIGINAL_SHA:
        return original, None, None
    try:
        release = Path(os.environ["LOCALAPPDATA"]) / "AlphaForge/releases/20261228-astra-futures"
        candidate, images, after = (
            json.loads((release / name).read_text(encoding="utf-8-sig"))
            for name in ("candidate.json", "images.json", "after.json")
        )
        rev, sha, asset = candidate["git_revision"], candidate["source_sha256"], after["asset"]
        services = after["services"]
        if not (
            rev == build["git_revision"] == images["revision"] == after["revision"] and rev != ORIGINAL
            and sha == build["source_sha256"] == images["fingerprint"] and sha != ORIGINAL_SHA
            and candidate["git_dirty"] is False
            and re.fullmatch("[0-9a-f]{40}", rev) and re.fullmatch("[0-9a-f]{64}", sha)
            and re.fullmatch(r"/static/js/main\.[a-f0-9]{8,64}\.js", asset) and asset != ORIGINAL_ASSET
            and all(
                re.fullmatch("sha256:[0-9a-f]{64}", images["images"][name])
                and images["images"][name] == services[name]["image_id"]
                for name in ("backend", "frontend")
            )
        ):
            return {}, None, None
        times = [datetime.fromisoformat(t.replace("Z", "+00:00")) for t in (
            services["backend"]["started"], services["frontend"]["started"], after["time"]
        )]
        if not all(t.tzinfo and t.astimezone(IST).date().isoformat() == DAY for t in times) or max(times) > times[2]:
            return {}, None, None
        return {**original, rev: asset}, int(times[0].timestamp() * 1000), int(max(times[:2]).timestamp() * 1000)
    except (AttributeError, KeyError, OSError, TypeError, ValueError, OverflowError):
        return {}, None, None


def chart_status(folder, build, symbols):
    """Verify the two draws independently, keyed to a journal-confirmed decision."""
    log = folder / "forward.ndjson"
    revision = build.get("git_revision")
    assets, decision_start, pair_start = _chart_builds(build)
    cohorts = {rev: dict(ready=False, checks=0, latest={}) for rev in assets}
    status = dict(ready=False, unreadable=0, mismatched_build=0, checks=0, latest={},
                  approved=bool(assets), decision_start_ms=decision_start, pair_start_ms=pair_start,
                  cohorts=cohorts)
    rows = []
    if log.is_file():
        for line in log.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                rev, at = row["revision"], row["at_ms"]
                if row["session"] != DAY or rev not in assets or type(at) is not int or (
                    pair_start is not None and (at >= pair_start if rev == ORIGINAL else at < pair_start)
                ):
                    status["mismatched_build"] += 1
                elif row["state"] == "READY":
                    cohorts[rev]["ready"] = True
                elif row.get("symbol") in RULE:
                    check = row.get("checked") or {}
                    if not cohorts[rev]["ready"] or (check.get("asset") and check["asset"] != assets[rev]):
                        status["mismatched_build"] += 1
                        continue
                    cohorts[rev]["checks"] += 1
                    cohorts[rev]["latest"][row["symbol"]] = {"at_ms": at, "state": row["state"]}
                    rows.append(row)
                else:
                    status["unreadable"] += 1
            except (AttributeError, TypeError, ValueError, KeyError):
                status["unreadable"] += 1
    if assets:
        status.update(cohorts[revision])
    for sym, result in symbols.items():
        if not result.get("api_matches_journal") or result["invalid"]:
            continue
        for event in result["events"]:
            bucket = (event["evidence_cutoff_ms"] - GRACE_MS - MINUTE) // 1000
            empty = {"index": "UNVERIFIED", "option": "UNVERIFIED"}
            visuals = {rev: empty.copy() for rev in assets}
            for row in rows:
                if not (
                    row["symbol"] == sym
                    and row.get("event_id") == event["id"]
                    and row.get("decision_ms") == event["decision_ms"]
                    and row.get("contract_key") == event["contract_key"]
                ):
                    continue
                rev = row["revision"]
                check = row.get("checked") or {}
                if not (
                    check.get("asset") == assets[rev]
                    and check.get("ok")
                    and check.get("timeframe") == "1m"
                    and check.get("event_id") == event["id"]
                ):
                    continue
                visual = visuals[rev]
                for pane in visual:
                    p = check.get(pane) or {}
                    draw = p.get("draw_ms", 0)
                    if not (
                        p.get("time") == bucket
                        and p.get("clicked")
                        and type(draw) is int
                        and (rev == ORIGINAL or draw >= pair_start)
                        and event["decision_ms"] <= draw <= row["at_ms"]
                    ):
                        continue
                    past = draw >= event["valid_until_ms"]
                    label = "TEST BUY " + event["side"] + (" · past" if past else "")
                    if p.get("label") == label and visual[pane] != "FRESH":
                        visual[pane] = (
                            ("PAST" if past else "FRESH") if p.get("price_match") else "PRICE_MISMATCH"
                        )
            # A restart can redraw the same call. Never combine panes across builds
            # or attribute a later redraw to the original decision.
            origin = revision if decision_start and event["decision_ms"] >= decision_start else ORIGINAL
            event["decision_revision"] = origin if assets else None
            event["paired_chart_by_revision"] = visuals
            event["paired_chart"] = visuals.get(origin, empty)
    return status


def main():
    clock = datetime.now(IST)
    if clock.date().isoformat() != DAY or sys.argv[1:] not in (
        [],
        [DAY],
        ["--session", DAY],
        [DAY, "--save"],
    ):
        return dict(session=DAY, state="OUTSIDE_BOOKED_SESSION")
    now = int(clock.timestamp() * 1000)
    session = Session("NIFTY", DAY)
    phase = "PREOPEN" if now < session.at(555) else "CLOSED" if now >= session.at(930) else "OPEN"
    build, status, stream = get("build-info"), get("upstox/status"), get("upstox/stream/status")

    def flag(row, key):
        return row.get(key) if type(row.get(key)) is bool else None

    symbols = {}
    with MongoClient(
        "mongodb://127.0.0.1:27017",
        retryWrites=False,
        serverSelectionTimeoutMS=3000,
        socketTimeoutMS=5000,
        directConnection=True,
    ) as client:
        for symbol in RULE:
            try:
                symbols[symbol] = check(client.alphaforge, Session(symbol, DAY), now)
            except Exception as exc:
                symbols[symbol] = dict(state="CHECK_UNAVAILABLE", error=type(exc).__name__)
    folder = Path(os.environ["LOCALAPPDATA"]) / "AlphaForge" / "astra-checkpoints" / DAY
    report = dict(
        session=DAY,
        checked_ist=clock.isoformat(),
        phase=phase,
        build={k: build.get(k) for k in ("git_revision", "source_sha256", "git_dirty")},
        charts=chart_status(folder, build, symbols),
        expires_at=status.get("expires_at"),
        connected=flag(status, "connected"),
        expired=flag(status, "expired"),
        stream_connected=flag(stream, "connected"),
        symbols=symbols,
    )
    if "--save" in sys.argv:
        target = folder / "forward"
        target.mkdir(parents=True, exist_ok=True)
        with (target / clock.strftime("%H%M%S%f.json")).open("x", encoding="utf-8") as output:
            json.dump(report, output, allow_nan=False)
    return report


if __name__ == "__main__":
    try:
        print(json.dumps(main(), allow_nan=False))
    except Exception as exc:
        print(json.dumps(dict(session=DAY, state="CHECK_UNAVAILABLE", error=type(exc).__name__)))
