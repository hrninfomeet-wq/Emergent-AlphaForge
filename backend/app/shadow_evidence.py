"""Session-frozen, forward-only probability estimates for the option research journal."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
from math import exp, isfinite

import numpy as np

from app.forward_validation import POLICY, evaluate_forward_promotion

VERSION = "index-shadow-v2"
SETUP = "breadth_resumption"
CONTROL = "price_only_resumption"
FEATURES = (
    "range_ratio",
    "body_ratio",
    "breadth_aligned",
    "spread_fraction",
    "risk_fraction",
    "minutes_from_open",
    "dte",
)
ARM = 0.55
# Keep the challenger responsive to new sessions without mixing any fitting
# observations into its subsequent calibration, validation or forward periods.
MODEL_WINDOW = 180


def split_expiry_routes(rows):
    """Never validate expiry-session rollover opportunities with ordinary-session results."""
    ordinary, rolled = [], []
    for row in rows:
        (rolled if row.get("features", {}).get("expiry_rollover") else ordinary).append(row)
    return ordinary, rolled


def collecting(reason="Collecting forward paper outcomes."):
    return {"eligible": False, "reason": reason, "profit_if_filled": None, "fill_rate": None}


def _vector(row):
    values = [row.get("features", {}).get(key) for key in FEATURES]
    if any(not isinstance(x, (int, float)) or not isfinite(x) for x in values):
        return None
    return np.asarray(values, dtype=float)


def _sigmoid(x):
    return 1 / (1 + exp(-max(-35.0, min(float(x), 35.0))))


def _fit(rows, label, calibration):
    """Store numerical parameters only. No pickle or inference-time sklearn dependency."""
    from sklearn.linear_model import LogisticRegression

    x = np.stack([_vector(row) for row in rows])
    centre = x.mean(axis=0)
    scale = x.std(axis=0)
    scale[scale < 1e-8] = 1
    y = [label(row) for row in rows]
    base = (sum(y) + 1) / (len(y) + 2)
    fit = {"centre": centre.tolist(), "scale": scale.tolist(), "base": base}
    if len(set(y)) < 2:
        return fit
    model = LogisticRegression(random_state=0).fit((x - centre) / scale, y)
    fit.update(weights=model.coef_[0].tolist(), bias=float(model.intercept_[0]))
    yc = [label(row) for row in calibration]
    if len(set(yc)) < 2:
        return {"base": (sum(yc) + 1) / (len(yc) + 2)}
    raw = [[_logit(fit, _vector(row))] for row in calibration]
    calibrator = LogisticRegression(random_state=0).fit(raw, yc)
    fit.update(slope=float(calibrator.coef_[0, 0]), offset=float(calibrator.intercept_[0]))
    return fit


def _logit(fit, x):
    return float(np.dot((x - fit["centre"]) / fit["scale"], fit["weights"]) + fit["bias"])


def _predict(fit, x):
    if "weights" not in fit:
        return fit["base"]
    return _sigmoid(_logit(fit, x) * fit["slope"] + fit["offset"])


def _interval(rows, days, value):
    """Resample whole contiguous five-session blocks, retaining zero-opportunity days."""
    sums, counts = Counter(), Counter()
    for r in rows:
        sums[r["session"]] += value(r)
        counts[r["session"]] += 1
    a = np.array([sums[d] for d in days])
    n = np.array([counts[d] for d in days])
    rng = np.random.default_rng(20261120)
    block = min(5, len(days))
    starts = rng.integers(len(days) - block + 1, size=(1000, (len(days) + block - 1) // block))
    ix = (starts[:, :, None] + np.arange(block)).reshape(1000, -1)[:, : len(days)]
    totals = n[ix].sum(axis=1)
    ok = totals > 0
    if not ok.all():
        return None
    return np.percentile(a[ix].sum(axis=1) / totals, [2.5, 97.5]).tolist()


def _filled(r):
    return int(r["status"] == "closed")


def _won(r):
    return int(r["net_rupees"] > 0)


def _usable(r):
    return (
        r["status"] in ("expired", "closed")
        and _vector(r) is not None
        and (r["status"] == "expired" or isinstance(r.get("net_rupees"), (int, float)))
    )


def _brier_ok(rows, fit, label, baseline, *, strict):
    errors = [(_predict(fit, _vector(r)) - label(r)) ** 2 for r in rows]
    reference = [(baseline - label(r)) ** 2 for r in rows]
    return bool(errors) and (sum(errors) < sum(reference) if strict else sum(errors) <= sum(reference) + 1e-9)


def build_evidence(rows, complete_days, as_of, *, version=VERSION):
    """Refit on prior dates only. Train, calibrate, validation and forward periods are disjoint."""
    days = sorted({d for d in complete_days if d < as_of})[-MODEL_WINDOW:]
    model = {**collecting(), "as_of": as_of, "version": version, "sessions": len(days), "bands": {}}
    if len(days) < 80 + POLICY["min_forward_sessions"]:
        return model
    # Calendar cuts stay identical for both indices when passed shared complete dates.
    train, calibration, reserved, forward = (set(days[:40]), set(days[40:60]), set(days[60:80]), days[80:])
    rows = [r for r in rows if r.get("policy_version") == version and r["session"] < as_of]
    inputs = [r for r in rows if r["setup"] == SETUP]
    usable = [r for r in inputs if _usable(r)]
    fit_rows = [r for r in usable if r["session"] in train]
    cal_rows = [r for r in usable if r["session"] in calibration]
    tprofit, cprofit = ([r for r in group if _filled(r)] for group in (fit_rows, cal_rows))
    if min(len(tprofit), len(cprofit)) < 20 or len({_won(r) for r in cprofit}) < 2:
        return model
    profit, fill = _fit(tprofit, _won, cprofit), _fit(fit_rows, _filled, cal_rows)
    freeze_base = lambda rs, label: (sum(label(r) for r in rs) + 1) / (len(rs) + 2)
    base_profit, base_fill = freeze_base(tprofit + cprofit, _won), freeze_base(fit_rows + cal_rows, _filled)
    for period in (reserved, set(forward)):
        sample = [r for r in usable if r["session"] in period]
        if not _brier_ok(
            [r for r in sample if _filled(r)], profit, _won, base_profit, strict=True
        ) or not _brier_ok(sample, fill, _filled, base_fill, strict=False):
            model["reason"] = "Forward probabilities have not beaten their baseline."
            return model
    target = [r for r in inputs if r["session"] in forward]
    forward_rows = [r for r in target if _usable(r)]
    if not target:
        return model
    controls = [r for r in rows if r["setup"] == CONTROL and r["session"] in forward]
    for cohort in ("near", "later"):
        # Zero-DTE is never pooled with validated non-expiry observations.
        in_cohort = lambda r: (
            0 < r["features"]["dte"] <= 2 if cohort == "near" else r["features"]["dte"] > 2
        )
        for lower in (ARM, 0.65, 0.75, 0.85):
            upper = {ARM: 0.65, 0.65: 0.75, 0.75: 0.85, 0.85: 1.01}[lower]
            selected = [
                r for r in forward_rows if in_cohort(r) and lower <= _predict(profit, _vector(r)) < upper
            ]
            closed = [r for r in selected if _filled(r)]
            if len(closed) < POLICY["min_forward_trades"]:
                continue
            daily = defaultdict(float)
            for r in closed:
                daily[r["session"]] += r["net_rupees"]
            check = evaluate_forward_promotion(
                daily_pnl=[daily[d] for d in forward],
                complete_sessions=len(forward),
                closed_trades=len(closed),
                option_coverage=len(forward_rows) / len(target),
                eod_violation_count=sum(r["status"] == "unresolved" for r in target),
                capital_enforced=True,
                config_hash=version,
                lots=1,
                session_dates=forward,
            )
            if not check["promotion_allowed"]:
                continue
            p_interval = _interval(closed, forward, _won)
            f_interval = _interval(selected, forward, _filled)
            ev_interval = _interval(selected, forward, lambda r: r.get("net_rupees", 0))
            predicted = np.mean([_predict(profit, _vector(r)) for r in closed])
            fill_pred = np.mean([_predict(fill, _vector(r)) for r in selected])
            # Stress uses market-observed adverse delayed quotes plus one extra spread; missing
            # quotes prevent a release. Compare with all price-only entries in the same DTE cohort.
            comparable = [
                r
                for r in controls
                if r.get("status") in ("closed", "expired")
                and isinstance(r.get("features", {}).get("dte"), (int, float))
                and in_cohort(r)
            ]
            if (
                not comparable
                or not p_interval
                or not f_interval
                or not ev_interval
                or ev_interval[0] <= 0
                or p_interval[1] - p_interval[0] > 0.20
                or f_interval[1] - f_interval[0] > 0.20
                or not f_interval[0] <= fill_pred <= f_interval[1]
                or not p_interval[0] <= predicted <= p_interval[1]
                or sum(daily.values()) <= max(daily.values())
                or any(r.get("stress_net") is None for r in closed)
                or sum(r["stress_net"] for r in closed) <= 0
                or sum(daily.values()) / len(selected)
                <= np.mean([r.get("net_rupees", 0) for r in comparable])
            ):
                continue
            model["bands"][f"{cohort}-{lower}"] = {
                "lower": lower,
                "upper": upper,
                "cohort": cohort,
                "profit_interval": p_interval,
                "fill_interval": f_interval,
                "trades": len(closed),
                "sessions": len({r["session"] for r in closed}),
                "net_per_alert": sum(daily.values()) / len(selected),
            }
    if model["bands"]:
        observed = np.stack([_vector(r) for r in fit_rows + cal_rows])
        model.update(
            eligible=True,
            reason=None,
            profit_model=profit,
            fill_model=fill,
            feature_min=observed.min(axis=0).tolist(),
            feature_max=observed.max(axis=0).tolist(),
        )
    return model


def opportunity(model, row):
    x = _vector(row)
    if row["setup"] != SETUP or not model or not model.get("eligible") or x is None:
        return collecting((model or {}).get("reason") or "Research setup.")
    if (
        model["as_of"] != row["session"]
        or (date.fromisoformat(row["contract"]["expiry"]) - date.fromisoformat(row["session"])).days <= 0
    ):
        return collecting("No validated model for this session and expiry.")
    if np.any(x < model["feature_min"]) or np.any(x > model["feature_max"]):
        return collecting("Market inputs are outside the model's observed range.")
    p, f = _predict(model["profit_model"], x), _predict(model["fill_model"], x)
    cohort = "near" if row["features"]["dte"] <= 2 else "later"
    for band in model["bands"].values():
        if band["cohort"] == cohort and band["lower"] <= p < band["upper"]:
            return {
                **band,
                "eligible": True,
                "profit_if_filled": p,
                "fill_rate": f,
                "as_of": model["as_of"],
                "version": model.get("version", VERSION),
            }
    return collecting("This score or expiry has insufficient forward evidence.")
