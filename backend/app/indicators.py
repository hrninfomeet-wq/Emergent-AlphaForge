"""Vectorized indicators ported from reference repo's JS. Pure functions on pd.Series/DataFrame."""
from __future__ import annotations
import numpy as np
import pandas as pd
from typing import Dict, Tuple
from app.cpr import cpr_levels
from app.session_spec import CAS_EFFECTIVE_ISO, CAS_END_MIN, CAS_START_MIN, CAS_REVISED_ISO
from app.vol_seasonality import attach_tod_tradeable


# --- Closing-auction handling ---------------------------------------------
# From 2026-08-03 the cash/index segment stops trading continuously at 15:15 and
# settles via a closing auction. No constituent trades during it, so the index
# freezes: identical zero-range bars from 15:15, then the auction close lands as
# one large jump bar (observed +200.95 points on NIFTY, 2026-08-03).
#
# Feeding that to a stateful indicator is actively harmful — ATR and Bollinger
# width decay toward zero across the flat bars, then every breakout / momentum
# gate fires on a synthetic gap. So auction bars are EXCLUDED from indicator
# input and the indicator holds its last real value across the window.
#
# Note the deliberate asymmetry with OHLC: `warehouse_ohlc` keeps these bars,
# because the 15:29 bar carries the official closing price and dropping it would
# make every daily close in the warehouse wrong. Indicators want them gone; the
# candle series needs them.


def cas_window_mask(df: pd.DataFrame) -> pd.Series:
    """Per-bar bool: True where the bar falls inside the closing auction.

    Date-aware by design — bars before `CAS_EFFECTIVE_ISO` are never flagged, so
    stored history and the backtests built on it are untouched. Derived from `ts`
    only. NaT timestamps compare False and read as pre-CAS, which is the safe
    default.
    """
    if "ts" not in df.columns or len(df) == 0:
        return pd.Series(False, index=df.index, dtype=bool)
    ist = pd.to_datetime(df["ts"], unit="ms", utc=True).dt.tz_convert("Asia/Kolkata")
    minute = ist.dt.hour * 60 + ist.dt.minute
    effective = pd.Timestamp(CAS_EFFECTIVE_ISO, tz="Asia/Kolkata")
    on_or_after = ist.dt.normalize() >= effective
    revised = ist.dt.normalize() >= pd.Timestamp(CAS_REVISED_ISO, tz="Asia/Kolkata")
    in_window = ((~revised & (minute >= CAS_START_MIN) & (minute < CAS_END_MIN))
                 | (revised & (minute >= 15 * 60 + 30) & (minute < 15 * 60 + 45)))
    return (on_or_after & in_window).fillna(False).astype(bool)


# --- Intra-session gap handling -------------------------------------------
# Warehouse candles are 1-minute and minute-aligned, so contiguous bars are
# exactly 60_000 ms apart. A larger delta WITHIN the same IST session is a hole
# (partial-day gap / half-day boundary). Overnight (cross-date) boundaries are a
# different IST date and are intentionally NOT flagged — the whole-frame EWM/
# rolling indicators are designed to carry across them.
MAX_CONTIGUOUS_GAP_MS = 60_000


def gap_before_mask(df: pd.DataFrame) -> pd.Series:
    """Per-bar bool: True where this bar is >1 min after the previous bar AND in
    the same IST session (calendar date). First bar is False. Derived from `ts`
    only, so it is independent of any pre-existing `session_date` column."""
    ts = df["ts"].to_numpy(dtype="int64")
    n = len(ts)
    out = np.zeros(n, dtype=bool)
    if n >= 2:
        ist_date = (pd.to_datetime(df["ts"], unit="ms", utc=True)
                    .dt.tz_convert("Asia/Kolkata").dt.normalize().to_numpy())
        delta = ts[1:] - ts[:-1]
        same_session = ist_date[1:] == ist_date[:-1]
        out[1:] = (delta > MAX_CONTIGUOUS_GAP_MS) & same_session
    return pd.Series(out, index=df.index)


CAS_MASK_COL = "in_cas_window"


def _hold_across(series: pd.Series, index) -> pd.Series:
    """Realign onto the full frame, giving auction bars a no-signal value.

    The right filler depends on what the column means:

      * **numeric** indicators are *state* (ema, rsi, atr, macd, supertrend) —
        holding the last real value is precisely "nothing happened".
      * **bool / object** columns here are per-bar *event* markers (`fvg`,
        `is_swing_high`, `nr7`, `inside_bar`). Forward-filling those would
        manufacture a fresh signal on every one of the ~15 suppressed bars, so
        they get their empty value (False / None) instead.

    Bool columns are cast back to bool as well — `reindex` introduces NaN, which
    would otherwise promote them to object and break downstream `&`/`|` masks.
    """
    out = series.reindex(index)
    if series.dtype == bool:
        return out.fillna(False).astype(bool)
    if series.dtype == object:
        return out.astype(object).where(out.notna(), None)
    return out.ffill()


def _realign_across_cas(out, index):
    if isinstance(out, tuple):
        return tuple(_hold_across(s, index) for s in out)
    if isinstance(out, dict):
        return {key: _hold_across(value, index) for key, value in out.items()}
    return _hold_across(out, index)


def _split_on_gap(df: pd.DataFrame, fn, *, mask_col: str = "gap_before"):
    """Apply `fn` to each gap-bounded contiguous slice of `df` and reassemble.

    `fn(sub_df)` returns a Series, a tuple[Series, ...], or a dict[str, Series].
    Fast-path: when there is no intra-session gap, return `fn(df)` unchanged so
    gap-free windows are byte-identical to the pre-change computation. When gaps
    exist, split at each gap boundary into contiguous positional slices, apply
    `fn` per slice (each re-warms from its first row), and concatenate the parts
    back in order (slices keep the original index, so the result realigns).
    """
    gb = df[mask_col].to_numpy(dtype=bool)
    if not gb.any():
        return fn(df)
    cuts = np.flatnonzero(gb).tolist()
    starts = [0, *cuts]
    ends = [*cuts, len(gb)]
    parts = [fn(df.iloc[s:e]) for s, e in zip(starts, ends)]
    first = parts[0]
    if isinstance(first, tuple):
        return tuple(pd.concat([p[k] for p in parts]) for k in range(len(first)))
    if isinstance(first, dict):
        return {key: pd.concat([p[key] for p in parts]) for key in first}
    return pd.concat(parts)


def _reset_on_gap(df: pd.DataFrame, fn, *, mask_col: str = "gap_before",
                  cas_col: str = CAS_MASK_COL):
    """Apply `fn` gap-safely, with closing-auction bars excluded from the input.

    Two independent corrections compose here:
      * intra-session gaps split the frame so each contiguous slice re-warms
      * auction bars are dropped before computing, then the result is realigned
        with the last real value held across the window

    Fast-path: a frame with no auction bars takes the original code path
    untouched, so every pre-2026-08-03 window stays byte-identical to the
    pre-change computation. Dropping the auction bars cannot manufacture a false
    gap either — they sit at the very end of the session, so the bar that follows
    is next-day 09:15, and `gap_before_mask` never flags a cross-date boundary.
    """
    if cas_col not in df.columns:
        return _split_on_gap(df, fn, mask_col=mask_col)
    cas = df[cas_col].to_numpy(dtype=bool)
    if not cas.any():
        return _split_on_gap(df, fn, mask_col=mask_col)
    live = df.loc[~cas]
    if live.empty:
        return _split_on_gap(df, fn, mask_col=mask_col)
    return _realign_across_cas(_split_on_gap(live, fn, mask_col=mask_col), df.index)


def ema(series: pd.Series, length: int) -> pd.Series:
    return series.ewm(span=length, adjust=False).mean()


def rsi(series: pd.Series, length: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    avg_gain = gain.ewm(alpha=1 / length, min_periods=length, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / length, min_periods=length, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def macd(series: pd.Series, fast=12, slow=26, signal=9) -> Tuple[pd.Series, pd.Series, pd.Series]:
    fast_ema = ema(series, fast)
    slow_ema = ema(series, slow)
    macd_line = fast_ema - slow_ema
    signal_line = ema(macd_line.fillna(0), signal)
    hist = macd_line - signal_line
    return macd_line, signal_line, hist


def true_range(df: pd.DataFrame) -> pd.Series:
    h, l, c = df["high"], df["low"], df["close"]
    pc = c.shift(1)
    return pd.concat([(h - l).abs(), (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)


def atr(df: pd.DataFrame, length: int = 14) -> pd.Series:
    tr = true_range(df)
    return tr.ewm(alpha=1 / length, min_periods=length, adjust=False).mean()


def session_vwap(df: pd.DataFrame) -> pd.Series:
    typical = (df["high"] + df["low"] + df["close"]) / 3
    vol = df["volume"].fillna(0)
    has_volume = (vol > 0).any()
    if has_volume:
        return (typical * vol).cumsum() / vol.cumsum().replace(0, np.nan)
    return typical.expanding().mean()


def adx(df: pd.DataFrame, length: int = 14) -> pd.Series:
    h, l, c = df["high"], df["low"], df["close"]
    up = h.diff()
    dn = -l.diff()
    plus_dm = np.where((up > dn) & (up > 0), up, 0.0)
    minus_dm = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = true_range(df)
    atr_s = tr.ewm(alpha=1 / length, min_periods=length, adjust=False).mean()
    plus_di = 100 * pd.Series(plus_dm, index=df.index).ewm(alpha=1 / length, min_periods=length, adjust=False).mean() / atr_s
    minus_di = 100 * pd.Series(minus_dm, index=df.index).ewm(alpha=1 / length, min_periods=length, adjust=False).mean() / atr_s
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return dx.ewm(alpha=1 / length, min_periods=length, adjust=False).mean()


def choppiness_index(df: pd.DataFrame, length: int = 14) -> pd.Series:
    h, l = df["high"], df["low"]
    tr = true_range(df)
    sum_tr = tr.rolling(length).sum()
    high_n = h.rolling(length).max()
    low_n = l.rolling(length).min()
    chop = 100 * np.log10(sum_tr / (high_n - low_n).replace(0, np.nan)) / np.log10(length)
    return chop


def velocity_accel(close: pd.Series, vel_n: int = 2, z_window: int = 60):
    """Z-scored velocity (n-bar return) and acceleration (its change). Causal:
    trailing rolling stats only. Returns (vel_z, accel_z)."""
    def _z(s: pd.Series) -> pd.Series:
        mu = s.rolling(z_window, min_periods=max(2, z_window // 2)).mean()
        sd = s.rolling(z_window, min_periods=max(2, z_window // 2)).std(ddof=0)
        out = (s - mu) / sd.replace(0, np.nan)
        return out.replace([np.inf, -np.inf], np.nan)
    vel = close.diff(vel_n)
    accel = vel.diff()
    return _z(vel), _z(accel)


def variance_ratio(close: pd.Series, q: int = 4, lookback: int = 90, scale: float = 0.5):
    """Lo-MacKinlay variance ratio over a trailing window: VR>1 trend, <1
    mean-revert, ~1 random walk. regime_score = clip((VR-1)/scale, -1, 1).
    Causal. Returns (vr, regime_score)."""
    logp = np.log(close.clip(lower=1e-9))
    r1 = logp.diff()
    rq = logp.diff(q)
    var1 = r1.rolling(lookback, min_periods=max(q + 2, lookback // 2)).var(ddof=1)
    varq = rq.rolling(lookback, min_periods=max(q + 2, lookback // 2)).var(ddof=1)
    vr = varq / (q * var1.replace(0, np.nan))
    vr = vr.replace([np.inf, -np.inf], np.nan)
    regime_score = ((vr - 1.0) / max(scale, 1e-6)).clip(-1.0, 1.0)
    return vr, regime_score


def bollinger(close: pd.Series, length: int = 20, mult: float = 2.0):
    mid = close.rolling(length).mean()
    sd = close.rolling(length).std(ddof=0)
    return mid + mult * sd, mid - mult * sd, mid


def keltner(df: pd.DataFrame, length: int = 20, atr_mult: float = 1.5):
    mid = ema(df["close"], length)
    a = atr(df, length)
    return mid + atr_mult * a, mid - atr_mult * a


def squeeze(df: pd.DataFrame, bb_len: int = 20, bb_mult: float = 2.0,
            kc_len: int = 20, kc_atr_mult: float = 1.5, mom_len: int = 20):
    """TTM-style squeeze. on = Bollinger inside Keltner (compression);
    fire = released this bar (single-bar edge); mom = close minus the
    Donchian-mid/SMA midline (sign+slope of expansion). Causal."""
    bb_u, bb_l, _ = bollinger(df["close"], bb_len, bb_mult)
    kc_u, kc_l = keltner(df, kc_len, kc_atr_mult)
    on = ((bb_l > kc_l) & (bb_u < kc_u)).fillna(False).astype(bool)
    on_prev = np.concatenate([[False], on.to_numpy()[:-1]])
    fire = pd.Series(on_prev & ~on.to_numpy(), index=on.index, dtype=bool)
    hh = df["high"].rolling(mom_len).max()
    ll = df["low"].rolling(mom_len).min()
    midline = (((hh + ll) / 2) + df["close"].rolling(mom_len).mean()) / 2
    mom = df["close"] - midline
    return on, fire, mom


def supertrend(df: pd.DataFrame, period: int = 10, mult: float = 3.0):
    """ATR-banded trailing trend with a path-dependent flip. Causal (bar i uses
    only finalized bands through i-1). Returns (supertrend_line, st_dir ±1)."""
    hl2 = (df["high"] + df["low"]) / 2.0
    a = atr(df, period)
    upper = (hl2 + mult * a).to_numpy()
    lower = (hl2 - mult * a).to_numpy()
    close = df["close"].to_numpy()
    n = len(df)
    f_up = upper.copy()
    f_lo = lower.copy()
    st = np.full(n, np.nan)
    d = np.ones(n, dtype=int)
    for i in range(1, n):
        f_up[i] = upper[i] if (np.isnan(f_up[i - 1]) or upper[i] < f_up[i - 1] or close[i - 1] > f_up[i - 1]) else f_up[i - 1]
        f_lo[i] = lower[i] if (np.isnan(f_lo[i - 1]) or lower[i] > f_lo[i - 1] or close[i - 1] < f_lo[i - 1]) else f_lo[i - 1]
        if close[i] > f_up[i - 1]:
            d[i] = 1
        elif close[i] < f_lo[i - 1]:
            d[i] = -1
        else:
            d[i] = d[i - 1]
        st[i] = f_lo[i] if d[i] == 1 else f_up[i]
    return pd.Series(st, index=df.index), pd.Series(d, index=df.index)


def vwap_sigma_bands(df: pd.DataFrame):
    """Price-based standard-deviation bands around session VWAP (matches
    session_vwap's volume-zero fallback). Requires `vwap` + `session_date`
    columns. Per-session expanding sigma (causal). Returns
    (sigma, u1, u2, l1, l2)."""
    typical = (df["high"] + df["low"] + df["close"]) / 3.0
    dev2 = (typical - df["vwap"]) ** 2
    sigma = pd.Series(index=df.index, dtype="float64")
    for _, g in df.groupby("session_date", sort=False):
        sigma.loc[g.index] = np.sqrt(dev2.loc[g.index].expanding().mean())
    return sigma, df["vwap"] + sigma, df["vwap"] + 2 * sigma, df["vwap"] - sigma, df["vwap"] - 2 * sigma


def nr7(df: pd.DataFrame) -> pd.Series:
    """Per-bar flag: the PRIOR completed session's range was the narrowest of
    its preceding 7 sessions (Crabel NR7 -> today may expand). Causal: today's
    own (incomplete) range is never used. Requires `session_date`."""
    g = df.groupby("session_date", sort=False)
    rng = (g["high"].max() - g["low"].min()).sort_index()
    is_nr7 = rng <= rng.rolling(7, min_periods=2).min()
    prior_arr = np.concatenate([[False], is_nr7.to_numpy()[:-1]])
    prior = pd.Series(prior_arr, index=is_nr7.index, dtype=bool)
    return df["session_date"].map(prior).fillna(False).astype(bool)


def fibonacci_levels(swing_high: float, swing_low: float) -> dict:
    """Standard Fibonacci retracement levels."""
    diff = swing_high - swing_low
    return {
        "0.0": swing_low,
        "0.236": swing_low + 0.236 * diff,
        "0.382": swing_low + 0.382 * diff,
        "0.5": swing_low + 0.5 * diff,
        "0.618": swing_low + 0.618 * diff,
        "0.786": swing_low + 0.786 * diff,
        "1.0": swing_high,
        "1.272": swing_low + 1.272 * diff,
        "1.618": swing_low + 1.618 * diff,
    }


def detect_fvg(df: pd.DataFrame) -> pd.Series:
    """Fair Value Gap detection — 3-candle imbalance (vectorized).

    A bullish ("UP") FVG at bar i is when low[i] > high[i-2]; a bearish ("DOWN")
    FVG is when high[i] < low[i-2]. The two are mutually exclusive (low <= high
    on every bar). Returns 'UP', 'DOWN', or None per row, indexed like df.

    Vectorized with positional `shift(2)` to match the original `iloc[i-2]`
    logic. The first two rows compare against NaN (shift fill), which yields
    False, so they remain None — identical to the prior loop that started at
    i=2. This replaces an O(n) Python loop that held the GIL and could stall
    the event loop on large (full-history) frames.
    """
    high = df["high"]
    low = df["low"]
    up = (low > high.shift(2)).to_numpy(dtype=bool, na_value=False)
    down = (high < low.shift(2)).to_numpy(dtype=bool, na_value=False)
    out = np.full(len(df), None, dtype=object)
    out[up] = "UP"
    out[down] = "DOWN"
    return pd.Series(out, index=df.index, dtype=object)


def detect_swing_points(df: pd.DataFrame, lookback: int = 5) -> pd.DataFrame:
    """Mark swing highs/lows using a CAUSAL trailing window (no look-ahead).

    IMPORTANT: this must never peek at future bars. A centered rolling window
    (center=True) would confirm a swing using bars that, at decision time, have
    not happened yet — silently making any strategy that reads these columns
    look-ahead biased and over-optimistic. We therefore confirm a swing only
    using the trailing `2*lookback+1` bars ending at the current bar. A swing
    high/low is flagged when the window's extreme occurs at its right edge
    (i.e. the most recent bar is the highest high / lowest low so far).
    """
    out = df.copy()
    window = 2 * lookback + 1
    roll_high_max = df["high"].rolling(window, min_periods=1).max()
    roll_low_min = df["low"].rolling(window, min_periods=1).min()
    out["is_swing_high"] = df["high"] >= roll_high_max
    out["is_swing_low"] = df["low"] <= roll_low_min
    return out


def candle_geometry(df: pd.DataFrame, *, z_window: int = 60) -> Dict[str, pd.Series]:
    """Always-on 1-bar candle geometry (no carry-forward, fully causal).

    body_frac / upper_wick_frac / lower_wick_frac are fractions of the bar range
    (0 on a zero-range bar). inside_bar is 2-bar range containment. close_z is the
    trailing rolling z-score of close (NaN until `z_window` bars exist). These are
    additive columns no existing strategy references, so emitting them keeps both
    the monolithic and cached enrichment paths byte-identical for existing trades.
    """
    o, h, l, c = df["open"], df["high"], df["low"], df["close"]
    rng = (h - l)
    safe = rng.where(rng > 0, np.nan)
    body = (c - o).abs()
    upper = h - np.maximum(o, c)
    lower = np.minimum(o, c) - l
    body_frac = (body / safe).fillna(0.0)
    upper_wick_frac = (upper / safe).fillna(0.0)
    lower_wick_frac = (lower / safe).fillna(0.0)
    inside_bar = ((h < h.shift(1)) & (l > l.shift(1))).fillna(False).astype(bool)
    mean = c.rolling(z_window, min_periods=z_window).mean()
    std = c.rolling(z_window, min_periods=z_window).std(ddof=0)
    close_z = (c - mean) / std.replace(0.0, np.nan)
    return {
        "body_frac": body_frac,
        "upper_wick_frac": upper_wick_frac,
        "lower_wick_frac": lower_wick_frac,
        "inside_bar": inside_bar,
        "close_z": close_z,
    }


def precompute_all_indicators(df: pd.DataFrame, params: dict | None = None,
                              segment: str = "spot") -> pd.DataFrame:
    """Compute all indicators needed by built-in strategies. Returns enriched df.

    `segment` describes what `df` holds. The default "spot" is correct for every
    current caller — this is the cash/index signal series. Pass "options" for an
    F&O premium series: derivatives trade continuously through the cash closing
    auction, so their bars are real and must NOT be suppressed.
    """
    p = params or {}
    df = df.copy()
    # Written before `gap_before` to match the `indicator_groups.GROUPS` order —
    # `test_indicator_equivalence` holds the two paths to identical column order.
    df[CAS_MASK_COL] = (
        pd.Series(False, index=df.index, dtype=bool) if segment == "options"
        else cas_window_mask(df)
    )
    df["gap_before"] = gap_before_mask(df)
    df["ema9"] = _reset_on_gap(df, lambda d: ema(d["close"], int(p.get("ema_fast", 9))))
    df["ema21"] = _reset_on_gap(df, lambda d: ema(d["close"], int(p.get("ema_slow", 21))))
    df["ema50"] = _reset_on_gap(df, lambda d: ema(d["close"], 50))
    df["rsi"] = _reset_on_gap(df, lambda d: rsi(d["close"], int(p.get("rsi_length", 14))))
    macd_line, signal_line, hist = _reset_on_gap(df, lambda d: macd(
        d["close"],
        int(p.get("macd_fast", 12)),
        int(p.get("macd_slow", 26)),
        int(p.get("macd_signal", 9)),
    ))
    df["macd_line"] = macd_line
    df["macd_signal"] = signal_line
    df["macd_hist"] = hist
    df["atr"] = _reset_on_gap(df, lambda d: atr(d, int(p.get("atr_length", 14))))
    df["adx"] = _reset_on_gap(df, lambda d: adx(d, int(p.get("adx_length", 14))))
    df["chop"] = _reset_on_gap(df, lambda d: choppiness_index(d, int(p.get("chop_length", 14))))
    # Session VWAP per day (anchored)
    df["dt"] = pd.to_datetime(df["ts"], unit="ms", utc=True).dt.tz_convert("Asia/Kolkata")
    _dt = df["dt"]
    if _dt.isna().any():
        # Exact strftime fallback preserves NaT -> NaN behavior byte-for-byte.
        df["session_date"] = _dt.dt.strftime("%Y-%m-%d")
        df["ist_time"] = _dt.dt.strftime("%H:%M")
    else:
        # Vectorized C-level integer extraction + string concat (no per-element strftime).
        _d = _dt.dt.normalize()
        df["session_date"] = (_d.dt.year.astype(str).str.zfill(4) + "-"
                              + _d.dt.month.astype(str).str.zfill(2) + "-"
                              + _d.dt.day.astype(str).str.zfill(2))
        df["ist_time"] = (_dt.dt.hour.astype(str).str.zfill(2) + ":"
                          + _dt.dt.minute.astype(str).str.zfill(2))
    vwap = pd.Series(index=df.index, dtype="float64")
    for _, group in df.groupby("session_date", sort=False):
        vwap.loc[group.index] = session_vwap(group)
    df["vwap"] = vwap
    df["atr_avg"] = _reset_on_gap(df, lambda d: d["atr"].rolling(100, min_periods=20).mean())
    df["fvg"] = _reset_on_gap(df, lambda d: detect_fvg(d))

    def _swing_cols(d):
        o = detect_swing_points(d, lookback=int(p.get("swing_lookback", 5)))
        return {"is_swing_high": o["is_swing_high"], "is_swing_low": o["is_swing_low"]}
    _sw = _reset_on_gap(df, _swing_cols)
    df["is_swing_high"] = _sw["is_swing_high"]
    df["is_swing_low"] = _sw["is_swing_low"]
    # --- adaptive toolkit columns (Plan 1) ---
    df["vel_z"], df["accel_z"] = _reset_on_gap(df, lambda d: velocity_accel(
        d["close"], int(p.get("vel_n", 2)), int(p.get("vel_z_window", 60))))
    df["vr"], df["regime_score"] = _reset_on_gap(df, lambda d: variance_ratio(
        d["close"], int(p.get("vr_q", 4)), int(p.get("vr_lookback", 90)), float(p.get("vr_scale", 0.5))))
    on, fire, mom = _reset_on_gap(df, lambda d: squeeze(
        d, int(p.get("bb_len", 20)), float(p.get("bb_mult", 2.0)),
        int(p.get("kc_len", 20)), float(p.get("kc_atr_mult", 1.5)), int(p.get("sqz_mom_len", 20))))
    df["squeeze_on"], df["squeeze_fire"], df["sqz_mom"] = on, fire, mom
    df["supertrend"], df["st_dir"] = _reset_on_gap(df, lambda d: supertrend(
        d, int(p.get("st_period", 10)), float(p.get("st_mult", 3.0))))
    sigma, u1, u2, l1, l2 = vwap_sigma_bands(df)
    df["vwap_sigma"], df["vwap_u1"], df["vwap_u2"], df["vwap_l1"], df["vwap_l2"] = sigma, u1, u2, l1, l2
    df["nr7"] = nr7(df)
    cpr = cpr_levels(
        df, float(p.get("cpr_narrow_pctile", 30.0)), float(p.get("cpr_wide_pctile", 70.0)),
        int(p.get("cpr_pctile_window", 20)))
    for c in cpr.columns:
        df[c] = cpr[c]
    # Opening-range-width feature (causal). Call the SAME group fn the memoized
    # path uses so output is byte-identical. Lazy import avoids a circular import
    # (indicator_groups imports from this module at top level).
    from app.indicator_groups import _compute_orb_width
    for c, s in _compute_orb_width(df, p).items():
        df[c] = s
    df["tod_tradeable"] = attach_tod_tradeable(
        df, int(p.get("tod_lookback_sessions", 20)), float(p.get("tod_min_atr_frac", 0.6)))
    for _gname, _gser in _reset_on_gap(df, lambda d: candle_geometry(d)).items():
        df[_gname] = _gser
    return df
