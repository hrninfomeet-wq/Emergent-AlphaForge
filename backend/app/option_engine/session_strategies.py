"""Dated ASTRA master membership. No changes to capture, replay, positions or execution."""
from datetime import datetime, timedelta

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.nse_calendar import is_trading_day
from .config import IST, MINUTE, OPEN, Session
from .policy import ARMS, WINDOWS
from .terms import require

COLLECTION = "astra_session_strategies_v1"
LAST = max(end for _, end in WINDOWS.values())
DB_CLOCK = {"$toLong": "$$NOW"}


class Changed(ValueError):
    """The editor is stale, or its target session has ended."""


def target(ms):
    """Only offer an editable session with at least one remaining ASTRA cut."""
    day = datetime.fromtimestamp(ms / 1000, IST).date()
    for offset in range(16):
        tag = (day + timedelta(days=offset)).isoformat()
        s = Session("NIFTY", tag)
        if is_trading_day(tag) and s.regular and ms < s.at(LAST - 1):
            return s
    raise ValueError("No upcoming ASTRA session")


def validate(names):
    require(isinstance(names, list) and len(names) <= len(ARMS)
            and all(n in ARMS for n in names) and len(set(names)) == len(names),
            "INVALID_STRATEGIES")
    return [n for n in ARMS if n in names]


def enabled(schedule, at):
    for change in reversed(schedule):
        if change["from_ms"] <= at:
            return change["enabled"]
    return ARMS


async def read(db, s):
    doc = await db[COLLECTION].find_one({"_id": s.day})
    if not doc or doc == {"_id": s.day, "changes": [], "revision": 0}:
        return [], 0
    require(doc["_id"] == s.day and type(doc.get("revision")) is int and doc["revision"] >= 1
            and isinstance(doc.get("changes"), list) and 0 < len(doc["changes"]) <= LAST-OPEN,
            "INVALID_SESSION_SETTINGS")
    prior = s.at(OPEN)-1
    for row in doc["changes"]:
        require(prior < row["from_ms"] < s.at(LAST) and row["from_ms"] % MINUTE == 0
                and 0 < row["saved_ms"] < row["from_ms"]
                and row["enabled"] == validate(row["enabled"]), "INVALID_SESSION_CHANGE")
        prior = row["from_ms"]
    return doc["changes"], doc["revision"]


def describe(s, schedule, revision, now):
    at = max(s.at(OPEN), now)
    active = list(enabled(schedule, at))
    pending = schedule[-1] if schedule and schedule[-1]["from_ms"] > at else None
    return dict(session=s.day, revision=revision, active=active, selected=pending["enabled"] if pending else active,
                effective_ms=pending["from_ms"] if pending else None, preopen=now < s.at(OPEN))


async def settings(db, now):
    s = target(now)
    schedule, revision = await read(db, s)
    return describe(s, schedule, revision, now)


async def save(db, payload, clock):
    require(isinstance(payload, dict) and set(payload) == {"session", "revision", "enabled"}
            and type(payload["revision"]) is int and payload["revision"] >= 0, "INVALID_SETTINGS")
    names = validate(payload["enabled"])
    s = target(clock())
    schedule, revision = await read(db, s)
    now = clock()
    if payload["session"] != s.day or revision != payload["revision"] or target(now).day != s.day:
        raise Changed()
    start = max(s.at(OPEN), (now // MINUTE + 1) * MINUTE)
    # Only the unstarted minute may be replaced. A real decision never moves.
    if schedule and schedule[-1]["from_ms"] == start:
        schedule.pop()
    if schedule and schedule[-1]["from_ms"] > start:
        raise Changed()
    # The write may have queued behind another operation. Reject it on the
    # database clock if the next minute has started. Even a late first upsert
    # then leaves only the untouched revision-zero record.
    timely = {"$lt": [DB_CLOCK, start]}
    updated = schedule + [dict(from_ms=start, saved_ms=DB_CLOCK, enabled=names)]
    try:
        result = await db[COLLECTION].find_one_and_update(
            {"_id": s.day, "revision": revision},
            [{"$set": {
                "changes": {"$cond": [timely, updated, {"$ifNull": ["$changes", []]}]},
                "revision": {"$cond": [timely, revision+1, revision]},
            }}], upsert=revision == 0, return_document=ReturnDocument.AFTER)
    except DuplicateKeyError:
        raise Changed() from None
    if not result or result["revision"] != revision+1:
        raise Changed()
    return describe(s, result["changes"], revision+1, now)


def include(schedule, event):
    return event["strategy"] in enabled(schedule, event["decision_ms"])


def previews(schedule, events, now):
    if not schedule:
        return events
    current = enabled(schedule, now)
    return [e for e in events if e["strategy"] in current and include(schedule, e)]


def lane_vote(schedule, result):
    """Only withdraw a recorded veto if the complete original offers explain it."""
    reason = result["arbitration"]
    if not schedule:
        return reason
    offers = result.get("signals", [])
    active = enabled(schedule, result["decision_ms"])
    if len(active) == len(ARMS) or not offers:
        return reason
    if reason == "SIDE_CONFLICT" and {v["side"] for v in offers} != {"CE", "PE"}:
        return reason
    kept = [v for v in offers if v["strategy"] in active]
    if len({v["side"] for v in kept}) > 1:
        return "SIDE_CONFLICT"
    return "SAME_SIDE_CONFIRMATION" if len({v["strategy"] for v in kept}) > 1 else "OBSERVATION_ONLY"
