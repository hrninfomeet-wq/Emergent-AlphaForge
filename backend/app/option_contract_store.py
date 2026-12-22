"""Persistence helpers for option contract metadata."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable
from pymongo.errors import DuplicateKeyError

from app.instruments import contract_identity_key


def _dated_key(token: str, expiry: str) -> str:
    return f"{token}|{datetime.strptime(expiry, '%Y-%m-%d'):%d-%m-%Y}"


async def _save_contract(collection, doc, first_seen):
    """Preserve both instruments when the exchange reuses a plain option token."""
    while True:
        token, expiry = doc["instrument_key"], doc.get("expiry_date")
        try:
            await collection.update_one(
                {"instrument_key": token, "expiry_date": expiry},
                {"$set": doc, "$setOnInsert": {"first_seen_at": first_seen}},
                upsert=True,
            )
            return
        except DuplicateKeyError:
            # The plain instrument_key index is unique. A concurrent insert
            # for the same contract becomes a normal update on retry.
            previous = await collection.find_one({"instrument_key": token}, {"_id": 0})
            if not previous or previous.get("expiry_date") == expiry:
                continue
            old_expiry = previous.get("expiry_date")
            if not old_expiry or not expiry or token.count("|") != 1:
                raise
        if old_expiry > expiry:
            doc = {**doc, "instrument_key": _dated_key(token, expiry)}
            continue
        # Archive before replacing. A retry can repeat the archive and a
        # competing refresh must still match the previous expiry to replace.
        archived = {**previous, "instrument_key": _dated_key(token, old_expiry)}
        await collection.update_one(
            {"instrument_key": archived["instrument_key"]}, {"$setOnInsert": archived}, upsert=True,
        )
        result = await collection.replace_one(
            {"instrument_key": token, "expiry_date": old_expiry}, {**doc, "first_seen_at": first_seen},
        )
        if result.matched_count:
            return


async def upsert_option_contracts(
    db: Any,
    contracts: Iterable[Dict[str, Any]],
    fetched_at: datetime | None = None,
) -> Dict[str, int]:
    """Upsert normalized option contracts by instrument key."""
    sync_time = fetched_at or datetime.now(timezone.utc)
    upserted = 0
    skipped = 0

    for contract in contracts or []:
        instrument_key = contract.get("instrument_key")
        if not instrument_key:
            skipped += 1
            continue

        doc = {
            **contract,
            "contract_key": contract.get("contract_key") or contract_identity_key(
                instrument_key, contract.get("expiry_date")),
            "last_synced_at": sync_time,
        }
        # Only the current/BOD-like master proves the contract was observable at
        # this time.  An expired-contract lookup is retrospective evidence.
        if str(contract.get("source") or "") == "current_option_contract":
            doc["master_snapshot_at"] = sync_time
        await _save_contract(db.option_contracts, doc, sync_time)
        upserted += 1

    return {"upserted": upserted, "skipped": skipped}
