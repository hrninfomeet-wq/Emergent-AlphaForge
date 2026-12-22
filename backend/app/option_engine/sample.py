"""Synthetic illustration only. Neither prices nor contract metadata are historical."""

from .config import Session
from .lab import SCHEMA


def sample():
    day = "2026-12-22"
    masters, events = {}, []
    for symbol, expiry, dte, level, direction in (
        ("NIFTY", day, 0, 25100, "CE"),
        ("SENSEX", "2026-12-24", 2, 82500, "PE"),
    ):
        s = Session(symbol, day)
        terms = []
        for i in range(20):
            key = f"{s.study.segment}|{9000000+i}"
            terms.append(
                dict(
                    instrument_key=key,
                    contract_key=f"{key}|{expiry}",
                    expiry=expiry,
                    dte=dte,
                    strike=level + i // 2 * 100,
                    side="PE" if i % 2 else "CE",
                    tick_paise=5,
                    lot_size=10,
                    freeze_qty=300,
                )
            )
        masters[symbol] = dict(
            known_ms=s.at(557),
            complete=True,
            expiries=[expiry, "2027-01-05"],
            terms=terms,
            shortlist=dict(received_ms=s.at(557) + 1000, keys=[t["contract_key"] for t in terms]),
        )

        def prices(now, mid):
            return dict(
                bid_paise=mid - 5,
                ask_paise=mid,
                bid_qty=200,
                ask_qty=200,
                quote_ms=now - 10,
                received_ms=now,
            )

        base = s.study.midpoint
        price = base * 3 // 2
        target = terms[0 if direction == "CE" else 1]["contract_key"]
        for m in range(560, 566):
            end = s.at(m)
            now = end + 10000
            cut = m // 5 * 5
            regime = dict(
                symbol=symbol,
                expiry=expiry,
                minute=cut,
                received_ms=s.at(cut) + 5000,
                vix_bps=1440,
                gap_bps=0,
                range_bps=50,
                above=4 if direction == "CE" else 1,
                members=5,
                pair="synthetic-fixed",
                pair_paise=base * 2 + 50,
                reference_paise=base * 2,
            )
            packet = dict(
                minute=m,
                decision_ms=now,
                source="shortlist",
                spot=dict(ts=end - 60000, close=level, available_ms=end + 500),
                bars=[],
            )
            if m == 560:
                packet.update(
                    context=dict(
                        open=level,
                        prior_close=level,
                        index_key=s.index_key,
                        ts=s.at(555),
                        received_ms=s.at(555) + 1,
                    ),
                    universe=dict(expiry=expiry, dte=dte, contracts=terms),
                )
            books = {}
            for t in terms if m == 560 else terms[:2]:
                key = t["contract_key"]
                premium = price if m == 565 and key == target else base
                packet["bars"].append(
                    dict(
                        contract_key=key,
                        ts=end - 60000,
                        close_paise=premium,
                        volume=100,
                        received_ms=end + 500,
                    )
                )
                books[key] = prices(now, premium)
            events.append(
                dict(
                    kind="bar",
                    symbol=symbol,
                    decision_ms=now,
                    spot=level,
                    spot_ms=end + 500,
                    regime=regime,
                    books=books,
                    inputs={"S5": packet},
                )
            )
        for offset, multiplier in [(500, 100), (2000, 200), (3000, 150), (3500, 149)]:
            ts = now + offset
            events.append(
                dict(
                    kind="quote",
                    symbol=symbol,
                    decision_ms=ts,
                    books={target: prices(ts, price * multiplier // 500 * 5)},
                )
            )
        ts = s.at(794)
        events.extend(
            [
                dict(kind="gap", symbol=symbol, decision_ms=ts),
                dict(
                    kind="quote",
                    symbol=symbol,
                    decision_ms=ts + 60000,
                    books={target: prices(ts + 60000, price)},
                ),
            ]
        )
    return dict(
        schema=SCHEMA,
        session=day,
        synthetic=True,
        masters=masters,
        events=sorted(events, key=lambda r: r["decision_ms"]),
    )
