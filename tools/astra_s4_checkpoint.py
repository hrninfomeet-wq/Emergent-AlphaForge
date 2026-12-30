"""Local one-shot read of the installed observer, for two scheduled expiries only.

Use pythonw -I -B for the scheduled task. No application credentials, account
access, data backfills or delivery to live signals. --probe never writes files.
"""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile

IST = timezone(timedelta(hours=5, minutes=30))
DATES = {"NIFTY": "2026-12-29", "SENSEX": "2026-12-31"}
VERSION = "s4-rejection-10m-v1"


def observe(day, symbol):
    docker = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Docker/Docker/resources/bin/docker.exe"
    cmd = [str(docker), "exec", "alphaforge_backend", "python", "-B", "-m",
           "scripts.astra_s4_forward", "--session", day, "--symbol", symbol]
    try:
        run = subprocess.run(cmd, timeout=30, capture_output=True, check=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        data = json.loads(run.stdout)
        if not (isinstance(data, dict) and data.get("version") == VERSION
                and data.get("session") == day and data.get("symbol") == symbol
                and data.get("observation_only") is True and type(data.get("checked_ms")) is int
                and isinstance(data.get("status"), str)):
            raise ValueError("Unexpected report")
        return data
    except (OSError, subprocess.SubprocessError, ValueError, TypeError) as exc:
        return dict(status="CHECK_FAILED", symbol=symbol, session=day, error=type(exc).__name__,
                    version=VERSION, observation_only=True)


def replace(path, data):
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(data)
    try:
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def save(base, now, result):
    # One writer per expiry. Register only the new output, never rehash past or unrelated files.
    day = now.strftime("%Y%m%d")
    name = "astra-forward-" + day
    folder = base / name / "s4"
    registry = base / "astra-retention" / (name + ".json")
    for subdir in (folder.parent, folder, registry.parent):
        subdir.mkdir(exist_ok=True)
        if subdir.resolve() != subdir:
            raise ValueError("Unexpected checkpoint directory")
    if registry.resolve() != registry:
        raise ValueError("Unexpected registry")
    ledger = json.loads(registry.read_bytes()) if registry.exists() else {}
    dest = folder / (result["symbol"] + "-" + now.strftime("%H%M%S%f") + ".json")
    key = "s4/" + dest.name
    if key in ledger or dest.exists() or dest.is_symlink():
        raise FileExistsError("Checkpoint already recorded")
    payload = json.dumps(result, allow_nan=False, separators=(",", ":")).encode()
    ledger[key] = hashlib.sha256(payload).hexdigest()
    replace(registry, json.dumps(ledger, sort_keys=True).encode())
    replace(dest, payload)
    return dest


def execute(day, symbol, now, probe=False):
    if DATES.get(symbol) != day:
        return "WRONG_EXPIRY", 2
    if not probe and (now.date().isoformat() != day or not 833 <= now.hour * 60 + now.minute <= 910):
        return "OUTSIDE_SESSION", 2
    result = observe(day, symbol)
    status = result["status"]
    if not probe:
        if "checked_ms" in result and abs(result["checked_ms"] - now.timestamp()*1000) > 35000:
            result = dict(status="CLOCK_MISMATCH", session=day, symbol=symbol, observation_only=True)
            status = result["status"]
        save((Path(os.environ["LOCALAPPDATA"])/"AlphaForge").resolve(strict=True), now, result)
    return status, 2 if status in {"CLOCK_MISMATCH", "CHECK_FAILED"} or (
        status == "WRONG_SESSION_DATE" and not probe) else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True)
    parser.add_argument("--symbol", required=True, choices=sorted(DATES))
    parser.add_argument("--probe", action="store_true")
    args = parser.parse_args()
    status, code = execute(args.session, args.symbol, datetime.now(IST), args.probe)
    print(status)
    raise SystemExit(code)
