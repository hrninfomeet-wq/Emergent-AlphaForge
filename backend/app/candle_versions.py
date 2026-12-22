"""Point-in-time reader from b47e0c0. No writer, migration or repair worker."""
FIELDS = ("open", "high", "low", "close", "volume")
META = ("bar_status", "bar_source", "bar_revision", "bar_end_ms", "available_ms",
        "repair_pending_ms")
MINUTE_MS = 60_000


def asof_candle(row, asof_ms, *, allow_legacy=False):
    """Select the last finalized version *known* by the decision wall clock."""
    try:
        ts = int(row["ts"])
        when = int(asof_ms)
        if ts + MINUTE_MS > when:
            return None
        versions = [*(row.get("bar_history") or []), row]
        for version in reversed(versions):
            available = version.get("available_ms")
            legacy = available is None and version.get("bar_status") is None and not version.get("bar_revision")
            if legacy:
                if not allow_legacy:
                    continue
            elif version.get("bar_status") != "final" or available is None or int(available) > when:
                continue
            if version.get("repair_pending_ms") and int(version["repair_pending_ms"]) <= when:
                return None
            return {**{k: row[k] for k in ("instrument", "datetime", "ts") if k in row},
                    **{k: version[k] for k in (*FIELDS, *META) if k in version}}
    except (TypeError, ValueError, KeyError, OverflowError):
        pass
    return None
