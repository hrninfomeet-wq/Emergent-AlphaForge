"""Pin independently supplied S6 membership and S2 cycle evidence before open.

The configured directory is a trusted operator input, never an upload endpoint.
Its publisher attests the dated top five, adjustments and previous listing.
Publication and filesystem times cannot stand in for local receipt.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import stat
from datetime import date, timedelta
from pathlib import Path

from pymongo.errors import DuplicateKeyError, PyMongoError

from app.nse_calendar import is_trading_day, trading_days_in_range

from . import preopen_study as study
from .config import OPEN, preopen_study, shared_enabled
from .terms import MissingEvidence, require, stamp

DIRECTORY = "ALPHAFORGE_ASTRA_MANIFEST_DIR"
SCHEMA = "astra-manifest-v1"
PARTS = ("basket", "cycle")
PROVENANCE = {"source", "version", "published_ms"}
MAX_BYTES = 16_384


def _unique(pairs):
    result = dict(pairs)
    require(len(pairs) == len(result), "DUPLICATE_MANIFEST_FIELD")
    return result


def _read(path, digest=None):
    require(path.is_absolute() and not str(path).startswith(("//", "\\\\")), "INVALID_MANIFEST_DIRECTORY")
    require(stat.S_ISREG(path.lstat().st_mode), "INVALID_MANIFEST_FILE")
    limit = MAX_BYTES if digest is None else study.MAX_HISTORY_BYTES
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    require(len(data) <= limit, "OVERSIZE_MANIFEST")
    if digest is not None:
        require(hashlib.sha256(data).hexdigest() == digest, "HISTORY_DIGEST_MISMATCH")
    return json.loads(data.decode("utf-8"), object_pairs_hook=_unique)


def _provenance(part, received):
    require(
        isinstance(part, dict)
        and all(
            isinstance(v, str) and 0 < len(v) <= 128 and v == v.strip() and v.isprintable()
            for v in (part.get("source"), part.get("version"))
        )
        and 0 < stamp(part.get("published_ms")) <= received,
        "INVALID_PROVENANCE",
    )


def _basket(s, part):
    keys, weights = part.get("keys"), part.get("weights_bps")
    prefix = s.study.segment[:3] + "_EQ|"
    require(
        set(part) == PROVENANCE | {"adjusted", "keys", "weights_bps"}
        and part["adjusted"] is True
        and isinstance(keys, list)
        and len(keys) == 5
        and all(
            isinstance(k, str)
            and k.startswith(prefix)
            and re.fullmatch(r"IN[A-Z0-9]{9}[0-9]", k[len(prefix) :])
            for k in keys
        )
        and len(set(keys)) == 5
        and isinstance(weights, list)
        and len(weights) == 5
        and all(type(w) is int and 0 < w <= 10_000 for w in weights)
        and weights == sorted(weights, reverse=True)
        and sum(weights) <= 10_000,
        "INVALID_DATED_BASKET",
    )
    return part


async def _cycle(db, s, book, part, root=None):
    prior = part.get("previous_expiry")
    try:
        previous = date.fromisoformat(prior)
    except (TypeError, ValueError) as exc:
        raise MissingEvidence("INVALID_PREVIOUS_EXPIRY") from exc
    require(
        previous.isoformat() == prior
        and is_trading_day(prior)
        and 0 < (date.fromisoformat(s.day) - previous).days <= 14,
        "INVALID_PREVIOUS_EXPIRY",
    )
    days = trading_days_in_range((previous + timedelta(days=1)).isoformat(), s.day)
    require(days and days[-1] == s.day and len(days) <= 9, "ANCHOR_INCOMPLETE")
    keys = part.get("keys")
    extended = "preopen_sha256" in part
    if extended:
        require(preopen_study() and root and isinstance(part["preopen_sha256"], str)
                and re.fullmatch("[a-f0-9]{64}", part["preopen_sha256"]), "INVALID_PREOPEN_STUDY")
    listed = {t["contract_key"] for t in book["terms"] if t["expiry"] == book["expiry"]}
    require(
        set(part) == PROVENANCE | {"previous_expiry", "keys"} | ({"preopen_sha256"} if extended else set())
        and isinstance(keys, list)
        and len(keys) <= 10
        and (keys or len(days) == 1)
        and all(isinstance(k, str) and k in listed for k in keys)
        and len(set(keys)) == len(keys),
        "INVALID_CYCLE_KEYS",
    )
    # The catalogue can disprove a stale attestation. Sparse history alone
    # cannot certify the preceding expiry, even if it looks like a normal week.
    intervening = await db.option_contracts.find_one(
        {"underlying": s.symbol, "expiry_date": {"$gt": prior, "$lt": s.day}}, {"_id": 1}
    )
    require(not intervening, "INTERVENING_EXPIRY")
    if extended:
        path = Path(root) / f"{s.symbol}-{s.day}.history.json"
        raw = await asyncio.to_thread(_read, path, part["preopen_sha256"])
        frozen = await asyncio.to_thread(study.freeze, s, book, part, days, raw)
        return dict(part, anchor=days[0], variant=study.CYCLE, frozen=frozen)
    return dict(part, anchor=days[0])


async def pin(db, s, book, name, validated, received, known):
    """Commit a validated section once. Manual and automatic writers share the same key."""
    require(name in PARTS and s.at(0) <= received <= known <= s.at(OPEN), "LATE_MANIFEST")
    _provenance(validated, received)
    scope = dict(schema=SCHEMA, symbol=s.symbol, session=s.day, expiry=book["expiry"])
    identity = dict(_id=f"{s.symbol}:{s.day}", **scope)
    table = db.astra_directional_manifest
    record = dict(validated, **scope, received_ms=received, known_ms=known)
    missing = {**identity, name: {"$exists": False}}
    patch = {"$set": {name: record}, "$max": {"known_ms": known}}
    try:
        await table.update_one(missing, patch, upsert=True)
        return "ACCEPTED"
    except DuplicateKeyError:
        winner = await table.find_one(identity, {name: 1})
        if winner and name not in winner:
            # Basket and cycle can race to create the same session document.
            # Fill only the still-missing section, never replace a pinned one.
            result = await table.update_one(missing, patch, upsert=False)
            if result.matched_count:
                return "ACCEPTED"
            winner = await table.find_one(identity, {name: 1})
        return "PINNED" if winner and name in winner else "MANIFEST_CONFLICT"


async def prepare(db, s, book, now_ms):
    """Call with the actual clock after session_book, retry missing sections until open."""
    root = os.getenv(DIRECTORY)
    if not root or not shared_enabled():
        return dict.fromkeys(PARTS, "OFF")
    start, deadline = stamp(now_ms()), s.at(OPEN)
    if not s.at(0) <= start <= deadline:
        return dict.fromkeys(PARTS, "OUTSIDE_PREOPEN")
    if not (
        s.regular
        and is_trading_day(s.day)
        and isinstance(book, dict)
        and (book.get("symbol"), book.get("session")) == (s.symbol, s.day)
        and s.at(0) <= stamp(book.get("known_ms")) <= start
        and is_trading_day(book.get("expiry"))
        and book["expiry"] >= s.day
    ):
        return dict.fromkeys(PARTS, "UNPROVEN_MASTER")

    scope = dict(schema=SCHEMA, symbol=s.symbol, session=s.day, expiry=book["expiry"])
    identity = dict(_id=f"{s.symbol}:{s.day}", **scope)
    table = db.astra_directional_manifest
    existing = await table.find_one({"_id": identity["_id"]}) or {}
    if existing and any(existing.get(k) != value for k, value in identity.items()):
        return dict.fromkeys(PARTS, "MANIFEST_CONFLICT")
    status = {name: "PINNED" for name in PARTS if name in existing}
    if len(status) == len(PARTS):
        return status
    try:
        payload = await asyncio.to_thread(_read, Path(root) / f"{s.symbol}-{s.day}.json")
        received = stamp(now_ms())
        require(start <= received <= deadline, "LATE_MANIFEST")
        require(
            isinstance(payload, dict)
            and set(payload) <= scope.keys() | set(PARTS)
            and all(payload.get(k) == value for k, value in scope.items()),
            "WRONG_MANIFEST_SCOPE",
        )
    except FileNotFoundError:
        return dict.fromkeys(PARTS, "MISSING") | status
    except MissingEvidence as exc:
        return dict.fromkeys(PARTS, str(exc)) | status
    except (OSError, ValueError, RecursionError):
        return dict.fromkeys(PARTS, "INVALID_MANIFEST") | status

    for name in PARTS:
        if name in status:
            continue
        if name not in payload:
            status[name] = "MISSING"
            continue
        try:
            part = payload[name]
            _provenance(part, received)
            if name == "cycle":
                validated = await _cycle(db, s, book, part, root)
            elif part.get("variant") == study.CASH:
                require(preopen_study() and set(part) == PROVENANCE | {
                    "keys", "membership_id", "variant", "actions_checked_ms"
                }, "INVALID_FIXED_CASH")
                validated = await study.membership(db, s, part)
            else:
                validated = _basket(s, part)
            status[name] = await pin(db, s, book, name, validated, received, stamp(now_ms()))
        except MissingEvidence as exc:
            status[name] = str(exc)
        except (KeyError, TypeError, ValueError, ArithmeticError, RecursionError):
            status[name] = "INVALID_MANIFEST"
        except (PyMongoError, TimeoutError, OSError):
            status[name] = "MANIFEST_UNAVAILABLE"
    return status
