"""Publish local historical research summaries. No access to the running app."""
import argparse
import csv
from datetime import datetime
import json
from pathlib import Path
from app.option_engine.config import IST


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def hm(m):
    return f"{m//60:02d}:{m%60:02d}" if m is not None else ""


def rupees(paise):
    return "" if paise is None else f"{paise/100:.2f}"


def dump(file, rows):
    with file.open("w", newline="", encoding="utf-8-sig") as out:
        w = csv.DictWriter(out, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def event(strategy, symbol, day, key, side, strike, lot, m, label, x, stress, ten):
    if "net" in x:
        assert m < x["first"] < x["last"] and (x["exit"]-x["entry"])*lot-x["fees"] == x["net"]
    return dict(strategy=strategy, symbol=symbol, date=day, side=side, strike=strike, contract=key,
                scenario=label, signal_minute_ist=hm(m), entry_ist=hm(x.get("first")), exit_ist=hm(x.get("last")),
                quantity=lot, entry_inr=rupees(x.get("entry")), exit_inr=rupees(x.get("exit")),
                costs_inr=rupees(x.get("fees")), net_inr=rupees(x.get("net")), stress_net_inr=rupees(stress),
                ten_minute_net_inr=rupees(ten), outcome=x.get("reason",x["state"]))


def assemble(root):
    results = read(root/"outcomes.json")
    ledger, dayrows = [], []
    for label, signals in [("Baseline", results["events"]), *results["variants"].items()]:
        for e in signals:
            dt = datetime.fromtimestamp(e["decision_ms"]/1000, IST)
            assert dt.date().isoformat() == e["day"]
            ledger.append(event(e["strategy"], e["symbol"], e["day"], e["contract_key"],
                e["side"], e["strike"], e["lot_size"], dt.hour*60+dt.minute, label, e,
                e.get("net_stress"), e["ten_minute"].get("net")))
    for folder in (root/"s5"/"earlier", root/"evaluation"/"s5"):
        for f in sorted(folder.glob("*-20??-??-??.json")):
            day = read(f)
            for t in day["signals"]:
                b = t["base_cost"]
                x = dict(state=b["state"])
                if b["state"] == "PRICED":
                    x.update(first=b["entry_minute"], last=b["exit_minute"], entry=b["entry_paise"],
                             exit=b["exit_paise"], net=b["net_paise"], fees=b["fees_paise"], reason=b["reason"])
                ledger.append(event("S5", day["symbol"], day["day"], t["key"], t["side"], t["strike"],
                    t["lot"], t["minute"], "Baseline", x, t["stress"].get("net_paise"),
                    t["ten_minute"].get("net_paise")))
    books = read(root/"expiry"/"archived.json")
    for day in read(root/"expiry"/"summary.json"):
        sym, d = day["symbol"], day["day"]
        observed = books[f"s5-current-close-v2:{sym}:{d}"]
        for name in ("S3","S4"):
            arm = day["arms"].get(name, {})
            base = arm.get("1", {})
            term = base.get("terminal") or {}
            dayrows.append(dict(symbol=sym, date=d, arm=name, range_bp=day.get("range_bps", ""),
                vix_1355=rupees(day.get("vix_bps")), vix_1400=rupees(day.get("pre_vix_bps")),
                filter=arm.get("filter",day.get("data_error")), pair_pinned="PAIR_PINNED" in base.get("reasons",{}),
                resets=base.get("resets",""), volume_ready_minutes=base.get("warm_minutes",""),
                ending=term.get("reason", day.get("data_error", "COMPLETE" if base else "FILTERED")),
                ended_ist=hm(term.get("minute")), signals=len(base.get("signals", [])),
                wider_book_signals=len(arm.get("2",{}).get("signals",[])),
                held_pair_signals=len(arm.get("hold_pair",{}).get("signals",[])) if name=="S3" else "",
                archived_vix_at_filter=any(observed["filter_vix"].values())))
    ledger.sort(key=lambda x:(x["date"],x["signal_minute_ist"],x["symbol"],x["strategy"]),reverse=True)
    return ledger, dayrows

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    root = parser.parse_args().root
    out = root / "report"
    out.mkdir(exist_ok=True)
    ledger, days = assemble(root)
    dump(out/"signals.csv", ledger)
    dump(out/"expiry-checks.csv", days)
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf8")
    base = [r for r in ledger if r["scenario"] == "Baseline"]
    assert all("<" not in str(r) and ">" not in str(r) for r in base)
    (out/"index.html").write_text(template.replace("__DATA__", json.dumps(base, allow_nan=False)),
                                  encoding="utf8")
    print(len(base), "baseline setups,", len(ledger)-len(base), "alternative scenarios,", len(days), "expiry checks")


if __name__ == "__main__":
    main()
