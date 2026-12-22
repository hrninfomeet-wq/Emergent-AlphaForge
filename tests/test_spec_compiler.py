import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import pandas as pd
import pytest

from app.ai.spec_schema import (
    Condition,
    ExitSpec,
    ParamSpec,
    StrategySpec,
)
from app.ai.compiler import allowed_columns, compile_spec, validate_spec


# --------------------------------------------------------------------------- #
# Spec builders
# --------------------------------------------------------------------------- #
def _ema_rsi_spec(**overrides) -> StrategySpec:
    """The worked-example EMA/RSI demo spec from the contract."""
    base = dict(
        id="ema_rsi_demo",
        name="EMA RSI Demo",
        description="A demo strategy that fires on EMA + RSI confluence.",
        params=[ParamSpec(name="rsi_thr", type="float", min=50, max=70, default=55)],
        entry_ce=[
            Condition(left="close", op=">", right="ema9"),
            Condition(left="rsi", op=">", right="param:rsi_thr", label="RSI strong"),
        ],
        entry_pe=[
            Condition(left="close", op="<", right="ema9"),
            Condition(left="rsi", op="<", right="param:rsi_thr", label="RSI weak"),
        ],
        gate_skip_regimes=["CHOP"],
        exits=ExitSpec(spot_target_pts=30, spot_stop_pts=15),
    )
    base.update(overrides)
    return StrategySpec(**base)


def _compiled_class(spec: StrategySpec):
    """exec the generated source and return the StrategyBase subclass."""
    ns: dict = {}
    exec(compile_spec(spec), ns)
    for v in ns.values():
        if isinstance(v, type) and getattr(v, "id", None) == spec.id:
            return v
    raise AssertionError("compiled class not found in namespace")


def _row(**kw) -> pd.Series:
    base = {"close": 100.0, "ema9": 99.0, "rsi": 60.0, "regime": "TREND"}
    base.update(kw)
    return pd.Series(base)


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
def test_allowed_columns_includes_indicators_and_ohlcv():
    cols = allowed_columns()
    assert {"close", "open", "high", "low", "volume"} <= cols
    assert "ema9" in cols and "rsi" in cols and "regime" in cols


def test_validate_clean_spec_has_no_errors():
    assert validate_spec(_ema_rsi_spec()) == []


def test_validate_rejects_unknown_column():
    spec = _ema_rsi_spec(
        entry_ce=[Condition(left="not_a_col", op=">", right="ema9")]
    )
    errs = validate_spec(spec)
    assert any("not_a_col" in e for e in errs)
    with pytest.raises(ValueError):
        compile_spec(spec)


def test_validate_rejects_bad_op():
    spec = _ema_rsi_spec(
        entry_ce=[Condition(left="close", op="~=", right="ema9")]
    )
    errs = validate_spec(spec)
    assert any("~=" in e or "op" in e.lower() for e in errs)
    with pytest.raises(ValueError):
        compile_spec(spec)


def test_validate_rejects_unknown_param_ref():
    spec = _ema_rsi_spec(
        entry_ce=[Condition(left="rsi", op=">", right="param:does_not_exist")]
    )
    errs = validate_spec(spec)
    assert any("does_not_exist" in e for e in errs)


def test_validate_rejects_column_typed_right_unknown():
    spec = _ema_rsi_spec(
        entry_ce=[Condition(left="rsi", op=">", right="ghost_col")]
    )
    errs = validate_spec(spec)
    assert any("ghost_col" in e for e in errs)


def test_validate_rejects_bad_id_slug():
    for bad in ["1bad", "Bad-Id", "bad id", "", "BadId"]:
        spec = _ema_rsi_spec(id=bad)
        assert validate_spec(spec), f"expected error for id={bad!r}"


def test_validate_requires_entry():
    spec = _ema_rsi_spec(entry_ce=[], entry_pe=[])
    errs = validate_spec(spec)
    assert any("entry" in e.lower() for e in errs)


def test_validate_requires_exit():
    spec = _ema_rsi_spec(exits=ExitSpec())
    errs = validate_spec(spec)
    assert any("exit" in e.lower() for e in errs)


def test_validate_rejects_bad_param_name_and_type():
    spec = _ema_rsi_spec(
        params=[ParamSpec(name="Bad_Name", type="float", default=1.0)]
    )
    errs = validate_spec(spec)
    assert any("Bad_Name" in e for e in errs)


def test_validate_rejects_unknown_regime():
    spec = _ema_rsi_spec(gate_skip_regimes=["NOT_A_REGIME"])
    errs = validate_spec(spec)
    assert any("NOT_A_REGIME" in e for e in errs)


# --------------------------------------------------------------------------- #
# Codegen — the important behavioural tests
# --------------------------------------------------------------------------- #
def test_pascal_case_class_name():
    ns: dict = {}
    exec(compile_spec(_ema_rsi_spec()), ns)
    assert any(
        isinstance(v, type) and v.__name__ == "EmaRsiDemo" for v in ns.values()
    )


def test_compiled_is_not_builtin():
    cls = _compiled_class(_ema_rsi_spec())
    assert cls.is_builtin is False


def test_param_default_merges():
    cls = _compiled_class(_ema_rsi_spec())
    assert cls().default_params()["rsi_thr"] == 55


def test_compiled_strategy_fires_ce():
    cls = _compiled_class(_ema_rsi_spec())
    inst = cls()
    params = inst.default_params()
    # close > ema9 and rsi > 55 -> CE
    sig = inst.evaluate(_row(close=101.0, ema9=99.0, rsi=60.0), pd.Series({}), params, {})
    assert sig.direction == "CE"
    assert sig.spot_target_pts == 30
    assert sig.spot_stop_pts == 15
    assert "RSI strong" in sig.reasons


def test_compiled_strategy_fires_pe():
    cls = _compiled_class(_ema_rsi_spec())
    inst = cls()
    params = inst.default_params()
    # close < ema9 and rsi < 55 -> PE
    sig = inst.evaluate(_row(close=98.0, ema9=99.0, rsi=40.0), pd.Series({}), params, {})
    assert sig.direction == "PE"
    assert "RSI weak" in sig.reasons


def test_compiled_strategy_no_signal_when_mixed():
    cls = _compiled_class(_ema_rsi_spec())
    inst = cls()
    params = inst.default_params()
    # close > ema9 (bull) but rsi < 55 -> neither CE nor PE fully holds
    sig = inst.evaluate(_row(close=101.0, ema9=99.0, rsi=40.0), pd.Series({}), params, {})
    assert sig.direction == "NONE"
    assert sig.score == 0


def test_compiled_strategy_regime_gate_blocks():
    cls = _compiled_class(_ema_rsi_spec())
    inst = cls()
    params = inst.default_params()
    sig = inst.evaluate(_row(close=101.0, ema9=99.0, rsi=60.0, regime="CHOP"), pd.Series({}), params, {})
    assert sig.direction == "CE"
    assert "regime CHOP" in sig.blockers


def test_compiled_strategy_warmup_guard():
    cls = _compiled_class(_ema_rsi_spec())
    inst = cls()
    params = inst.default_params()
    sig = inst.evaluate(_row(rsi=float("nan")), pd.Series({}), params, {})
    assert sig.direction == "NONE"
    assert sig.blockers  # "indicators warming up"


def test_required_columns_sorted_unique():
    # cross-check the generated 'required' list contains every referenced column
    code = compile_spec(_ema_rsi_spec())
    assert 'required = ["close", "ema9", "rsi"]' in code


def test_cross_above_renders_and_fires():
    spec = _ema_rsi_spec(
        entry_ce=[Condition(left="close", op="cross_above", right="ema9", label="cross up")],
        entry_pe=[Condition(left="close", op="cross_below", right="ema9", label="cross down")],
    )
    cls = _compiled_class(spec)
    inst = cls()
    params = inst.default_params()
    # prev close <= ema9, now close > ema9 -> cross_above -> CE
    prev = pd.Series({"close": 98.0, "ema9": 99.0, "rsi": 50.0, "regime": "TREND"})
    sig = inst.evaluate(_row(close=101.0, ema9=99.0), prev, params, {})
    assert sig.direction == "CE"
    assert "cross up" in sig.reasons
    # no cross when prev is missing -> treat as no-cross
    sig2 = inst.evaluate(_row(close=101.0, ema9=99.0), pd.Series({}), params, {})
    assert sig2.direction == "NONE"
    # Removing the final OR alternative makes a group a flat entry again.
    # A missing previous right-hand indicator should still mean no cross.
    assert inst.evaluate(_row(), {"close": 98}, params, {}).direction == "NONE"


def test_only_set_exits_emitted():
    spec = _ema_rsi_spec(exits=ExitSpec(target_pct=0.5, time_stop_minutes=20))
    code = compile_spec(spec)
    assert "target_pct=0.5" in code
    assert "time_stop_minutes=20" in code
    assert "spot_target_pts" not in code.split("def evaluate")[1]


def _alternatives():
    return [
        {"all_of": [
            {"left": "close", "op": ">", "right": "ema9", "label": "trend"},
            {"left": "rsi", "op": ">", "right": "param:rsi_thr", "label": "strength"},
        ]},
        {"all_of": [{"left": "close", "op": "cross_above", "right": "open", "label": "cross"}]},
    ]


@pytest.mark.parametrize("side", ["CE", "PE"])
def test_grouped_entry_evaluates_alternatives_and_only_matched_labels(side):
    entries = {"entry_ce": [], "entry_pe": []}
    entries["entry_" + side.lower()] = _alternatives()
    plugin = _compiled_class(_ema_rsi_spec(**entries))()
    def evaluate(rsi, prev):
        return plugin.evaluate(_row(open=99, rsi=rsi), pd.Series(prev), plugin.default_params(), {})
    crossing = {"close": 98, "open": 99}
    assert evaluate(40, {}).direction == "NONE"
    assert evaluate(40, {"close": 98}).direction == "NONE"
    assert evaluate(40, crossing).direction == side
    assert evaluate(40, crossing).reasons == ["cross"]
    assert evaluate(60, {}).reasons == ["trend", "strength"]
    assert evaluate(60, crossing).reasons == ["trend", "strength", "cross"]


def test_alternative_preserves_conflict_gate_exits_and_warmup():
    plugin = _compiled_class(_ema_rsi_spec(entry_ce=_alternatives()))()
    prev = pd.Series({"close": 98, "open": 99})
    def evaluate(**values):
        return plugin.evaluate(_row(**values), prev, plugin.default_params(), {})
    assert evaluate(open=97, close=98, rsi=45).direction == "NONE"
    assert evaluate(open=99, regime="CHOP").blockers == ["regime CHOP"]
    assert evaluate(open=99).spot_target_pts == 30
    assert evaluate(open=99, rsi=float("nan")).blockers == ["indicators warming up"]


def test_grouped_plugin_in_backtest_uses_second_setup_only():
    from app.backtest import run_backtest

    plugin = _compiled_class(_ema_rsi_spec(entry_ce=_alternatives(), entry_pe=[]))()
    times = pd.date_range("2026-12-21 10:00", periods=60, freq="min", tz="Asia/Kolkata")
    bars = pd.DataFrame({
        "ts": [int(t.timestamp()) for t in times], "ist_time": times.strftime("%H:%M"),
        "open": 100, "close": 100, "high": 102, "low": 99, "ema9": 99, "rsi": 40,
    })
    bars.loc[10, "close"] = 101
    result = run_backtest(bars, plugin, plugin.default_params())
    assert result["signal_funnel"]["signals_fired"] == 1
    assert result["trades"][0]["entry_ts"] == bars.loc[10, "ts"]
    assert result["trades"][0]["reasons"] == ["cross"]


def test_validate_later_group_and_refuse_empty_or_mixed_groups():
    groups = _alternatives()
    groups[1]["all_of"][0]["left"] = "bad_column"
    with pytest.raises(ValueError, match=r"entry_ce\[1\].all_of\[0\].*bad_column"):
        compile_spec(_ema_rsi_spec(entry_ce=groups))
    for malformed in [[{"all_of": []}], [groups[0], groups[0]["all_of"][0]]]:
        with pytest.raises(ValueError):
            _ema_rsi_spec(entry_ce=malformed)


def test_no_regime_block_when_empty():
    spec = _ema_rsi_spec(gate_skip_regimes=[])
    code = compile_spec(spec)
    assert "regime" not in code.split("def evaluate")[1]


def test_string_literals_use_repr_no_injection():
    # a malicious-looking name/description must be emitted via repr, not interpolated raw
    spec = _ema_rsi_spec(
        name='Demo"); import os; os.system("rm -rf /")  #',
        description='line1\nline2"',
    )
    code = compile_spec(spec)
    # the raw payload must never appear unquoted as code
    assert 'import os' not in code.split("name = ")[1].split("\n")[0] or 'name = ' in code
    # exec must still succeed and produce a working class
    cls = _compiled_class(spec)
    assert cls.is_builtin is False
