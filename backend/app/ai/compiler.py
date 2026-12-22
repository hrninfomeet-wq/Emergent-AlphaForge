"""Deterministic compiler: StrategySpec -> safe StrategyBase plugin source.

Two public functions:

  - validate_spec(spec) -> list[str]   (human-readable errors; empty == valid)
  - compile_spec(spec)  -> str         (Python source for a StrategyBase subclass)

SAFETY CONTRACT
---------------
The emitted source is a pure function of the *validated* spec. We never
interpolate an unvalidated string into code:

  * string literals (id/name/description/labels) are emitted via repr()
  * column names are emitted only AFTER they pass the allowed_columns() whitelist
  * numbers are emitted as numbers
  * param references are emitted as params["NAME"] only after the name is checked
    against the declared params

There is no eval/exec in the GENERATED code. compile_spec() raises ValueError if
the spec is invalid, so a caller can never get code from a bad spec.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Set

from app.ai.spec_schema import CMP_OPS, Condition, EntryGroup, EntryRules, StrategySpec

# Raw OHLCV columns that are always present alongside the computed indicators.
_RAW_OHLCV = {"open", "high", "low", "close", "volume"}

# Known regime labels (the gate may only skip these).
_KNOWN_REGIMES = {"TREND", "TREND_EXPANDING", "CHOP", "VOLATILE_CHOP", "MIXED", "UNKNOWN"}

_SLUG_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_PARAM_PREFIX = "param:"

# Modes that genuinely need an exit (a no-exit strategy only closes at 15:00).
_EXIT_REQUIRED_MODES = {"SCALP", "INTRADAY"}


def allowed_columns(required_features: "list | tuple" = (),
                    required_data: "list | tuple" = ()) -> Set[str]:
    """Whitelist of columns a Condition may reference.

    = grounding-catalog indicator columns (computed indicators + regime) + raw
    OHLCV, PLUS the columns of any DECLARED structural features (and their
    dependency closure). Advertise != allow: a feature column is only allowed
    once the strategy declares the feature in required_features, so a Spec can't
    reference fvg_top unless it asked for fvg_zones (which the engine then
    materializes for it). build_grounding_catalog() is imported lazily."""
    from app.ai.grounding import build_grounding_catalog

    cols = set(build_grounding_catalog()["indicator_columns"])
    cols |= _RAW_OHLCV
    if required_features:
        from app.features.registry import resolve_features
        for g in resolve_features(list(required_features)):
            cols |= set(g.columns)
    if required_data:
        # Same advertise-!=-allow rule for warehouse-backed columns: a Spec may
        # reference `vix` only once the strategy declares required_data=["vix"],
        # which is what makes the engine actually join it at load time.
        from app.data_columns import data_column_names
        cols |= set(data_column_names(list(required_data)))
    return cols


def _param_names(spec: StrategySpec) -> Set[str]:
    return {p.name for p in spec.params}


def _entry_groups(rules: EntryRules):
    """Yield a validation path suffix and the conditions for each setup."""
    if rules and isinstance(rules[0], EntryGroup):
        for index, group in enumerate(rules):
            yield f"[{index}].all_of", group.all_of
    elif rules:
        yield "", rules


def validate_spec(spec: StrategySpec) -> List[str]:
    """Return a list of human-readable errors (empty == valid)."""
    errors: List[str] = []
    # Declared features must exist; an unknown name is a clean validation error,
    # not an exception (resolve_features would otherwise raise FeatureError).
    from app.features.registry import FEATURE_REGISTRY
    unknown_feats = [f for f in spec.required_features if f not in FEATURE_REGISTRY]
    if unknown_feats:
        errors.append(
            f"required_features: unknown feature(s) {unknown_feats}; "
            f"available: {sorted(FEATURE_REGISTRY)}"
        )
    known_feats = [f for f in spec.required_features if f in FEATURE_REGISTRY]
    # Same treatment for warehouse-backed data columns: an unknown name is a
    # clean validation error (resolve_data_columns would otherwise raise), and a
    # KNOWN one widens the column allow-list — declaring is what makes the engine
    # join it, so a Spec may only reference `vix` once it has asked for it.
    from app.data_columns import DATA_COLUMN_REGISTRY
    unknown_data = [d for d in spec.required_data if d not in DATA_COLUMN_REGISTRY]
    if unknown_data:
        errors.append(
            f"required_data: unknown data column(s) {unknown_data}; "
            f"available: {sorted(DATA_COLUMN_REGISTRY)}"
        )
    known_data = [d for d in spec.required_data if d in DATA_COLUMN_REGISTRY]
    cols = allowed_columns(known_feats, known_data)
    pnames = _param_names(spec)

    # Premium-trigger config: validated against the SAME model the deployment
    # and the dispatcher use, so a spec cannot describe a config those would
    # reject. extra="forbid" surfaces here — which is precisely what an LLM
    # produces when it invents a field name.
    if spec.premium_trigger:
        from app.premium_trigger_config import PremiumTriggerConfig
        from app.premium_trigger_dispatch import premium_trigger_allowed_keys

        block = dict(spec.premium_trigger)
        # 1. Unknown keys are refused against the FULL shipped surface (the
        #    config's fields UNION the plugin's declared params). Validating
        #    against the config alone made 12 shipped capabilities — the lazy-leg
        #    knobs, leg_mode, entry_cutoff/exit_time, the session P&L caps and the
        #    VIX bounds — inexpressible, so an authored lazy-leg strategy came back
        #    as "couldn't map" while classify_rule correctly called it BUILDABLE_NOW.
        allowed = premium_trigger_allowed_keys()
        unknown = sorted(set(block) - allowed)
        if unknown:
            errors.append(
                f"premium_trigger: unknown field(s) {unknown}; allowed: {sorted(allowed)}")
        # 2. The CORE subset still goes through PremiumTriggerConfig, so its
        #    cross-field rules (momentum_pct XOR momentum_pts, paired trail,
        #    HH:MM shape) keep applying. Widening the surface must not weaken
        #    validation — the extra params travel around this model, the core
        #    never does.
        core = {k: v for k, v in block.items()
                if k in PremiumTriggerConfig.model_fields}
        try:
            PremiumTriggerConfig(**core)
        except Exception as exc:
            errors.append(f"premium_trigger: {exc}")
        # A premium-native strategy's evaluate() is never called (Track B runs
        # the session engine instead), so entry conditions alongside a config are
        # self-contradictory — they would be displayed to the user and silently
        # ignored by the engine. Refuse rather than install that.
        if spec.entry_ce or spec.entry_pe:
            errors.append(
                "premium_trigger cannot be combined with entry_ce/entry_pe: the "
                "premium session engine replaces evaluate(), so those entry "
                "conditions would never fire")

    # id must be a clean slug (it becomes a Python identifier + a filename).
    if not _SLUG_RE.match(spec.id or ""):
        errors.append(
            f"id {spec.id!r} is not a valid slug (must match ^[a-z][a-z0-9_]*$)"
        )

    # params: names valid, types valid (Literal already enforces type at parse,
    # but we re-check the name here).
    for p in spec.params:
        if not _SLUG_RE.match(p.name or ""):
            errors.append(
                f"param name {p.name!r} is not a valid identifier (^[a-z][a-z0-9_]*$)"
            )
        if p.type not in ("int", "float", "bool"):
            errors.append(f"param {p.name!r} has invalid type {p.type!r}")

    # at least one entry list non-empty — EXCEPT for a premium-native spec,
    # whose entry is the config's momentum trigger, not a per-bar condition.
    # (Requiring both would make every premium-native spec unbuildable, and the
    # check just above refuses combining them.)
    if not spec.entry_ce and not spec.entry_pe and not spec.premium_trigger:
        errors.append("at least one of entry_ce / entry_pe must be non-empty")

    # validate every condition in both entry lists
    for side, rules in (("entry_ce", spec.entry_ce), ("entry_pe", spec.entry_pe)):
        for suffix, conds in _entry_groups(rules):
            for i, c in enumerate(conds):
                errors.extend(_validate_condition(side + suffix, i, c, cols, pnames))

    # exits: at least one field set for SCALP/INTRADAY
    has_exit = any(
        getattr(spec.exits, f) is not None
        for f in ("spot_target_pts", "spot_stop_pts", "target_pct", "stop_pct", "time_stop_minutes")
    )
    # A premium-native strategy's exits live in its config (stop_pct/stop_pts/
    # target_pct/target_pts/trail), enforced by the premium session engine — not
    # in ExitSpec, which the generated (inert) evaluate never consults. Leaving
    # them unset there is legitimate: PremiumTriggerConfig permits a
    # ride-to-EOD position with no target at all.
    if not has_exit and not spec.premium_trigger and (set(spec.supported_modes) & _EXIT_REQUIRED_MODES):
        errors.append(
            "no exits set: a SCALP/INTRADAY strategy needs at least one exit "
            "(spot_target_pts/spot_stop_pts/target_pct/stop_pct/time_stop_minutes)"
        )

    # gate_skip_regimes within known labels
    for r in spec.gate_skip_regimes:
        if r not in _KNOWN_REGIMES:
            errors.append(
                f"gate_skip_regimes value {r!r} is not a known regime "
                f"(allowed: {', '.join(sorted(_KNOWN_REGIMES))})"
            )

    return errors


def _validate_condition(
    side: str, idx: int, c: Condition, cols: Set[str], pnames: Set[str]
) -> List[str]:
    where = f"{side}[{idx}]"
    out: List[str] = []

    if c.left not in cols:
        out.append(f"{where}: left {c.left!r} is not a known column")

    if c.op not in CMP_OPS:
        out.append(f"{where}: op {c.op!r} is not a valid operator (allowed: {', '.join(CMP_OPS)})")

    # right: number always fine; str must be 'param:NAME' (declared) or a column.
    if isinstance(c.right, str):
        if c.right.startswith(_PARAM_PREFIX):
            pname = c.right[len(_PARAM_PREFIX):]
            if pname not in pnames:
                out.append(f"{where}: right references undeclared param {pname!r}")
        elif c.right not in cols:
            out.append(f"{where}: right {c.right!r} is not a number, a declared param, or a known column")

    return out


# --------------------------------------------------------------------------- #
# Codegen
# --------------------------------------------------------------------------- #
def _pascal_case(slug: str) -> str:
    return "".join(part.capitalize() for part in slug.split("_") if part)


def _operand_columns(c: Condition) -> List[str]:
    """Columns referenced by a condition (left always; right if it is a column)."""
    out = [c.left]
    if isinstance(c.right, str) and not c.right.startswith(_PARAM_PREFIX):
        out.append(c.right)
    return out


def _render_operand(value, *, prev: bool = False) -> str:
    """Render the RIGHT operand (or a column) as a Python expression.

    - number  -> the numeric literal
    - 'param:NAME' -> params["NAME"]
    - column name -> float(row["col"]) (or float(prev.get("col")) when prev=True)
    """
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return repr(value)
    # str: param ref or column (both already validated)
    if value.startswith(_PARAM_PREFIX):
        return f'params[{value[len(_PARAM_PREFIX):]!r}]'
    if prev:
        return f'float(prev.get({value!r}))'
    return f'float(row[{value!r}])'


def _render_condition(c: Condition) -> str:
    """Render one Condition to a parenthesised boolean Python sub-expression."""
    left = f'float(row[{c.left!r}])'
    right = _render_operand(c.right)

    if c.op in (">", ">=", "<", "<=", "==", "!="):
        return f"({left} {c.op} {right})"

    if c.op in ("cross_above", "cross_below"):
        current_op, previous_op = (">", "<=") if c.op == "cross_above" else ("<", ">=")
        # A partial previous bar cannot establish a cross. Other setups can
        # still match even when one of this comparison's inputs is missing.
        ready = " and ".join(f"pd.notna(prev.get({col!r}))" for col in _operand_columns(c))
        return (
            f"({ready} and {left} {current_op} {right} "
            f"and float(prev.get({c.left!r})) {previous_op} {_render_operand(c.right, prev=True)})"
        )

    # Unreachable: validate_spec rejects unknown ops before codegen.
    raise ValueError(f"unhandled op {c.op!r}")


def _render_and(conds: List[Condition]) -> str:
    if not conds:
        return "False"
    return " and ".join(_render_condition(c) for c in conds)


def _required_columns(spec: StrategySpec) -> List[str]:
    cols: Set[str] = set()
    for rules in (spec.entry_ce, spec.entry_pe):
        for _, conds in _entry_groups(rules):
            for c in conds:
                cols.update(_operand_columns(c))
    return sorted(cols)


def _param_schema_literal(spec: StrategySpec) -> str:
    """Emit the parameter_schema dict source (numbers as numbers, no eval)."""
    if not spec.params:
        return "{}"
    lines = ["{"]
    for p in spec.params:
        parts = [f'"type": {p.type!r}']
        if p.min is not None:
            parts.append(f'"min": {p.min!r}')
        if p.max is not None:
            parts.append(f'"max": {p.max!r}')
        parts.append(f'"default": {p.default!r}')
        lines.append(f'        {p.name!r}: {{{", ".join(parts)}}},')
    lines.append("    }")
    return "\n".join(lines)


def _exit_kwargs(spec: StrategySpec) -> List[str]:
    """Only the exit kwargs that are set (non-None)."""
    out: List[str] = []
    for f in ("spot_target_pts", "spot_stop_pts", "target_pct", "stop_pct", "time_stop_minutes"):
        v = getattr(spec.exits, f)
        if v is not None:
            out.append(f"{f}={v!r}")
    return out


def _reasons_literal(conds: List[Condition]) -> str:
    labels = [c.label for c in conds if c.label]
    return repr(labels)


def _emit_entry(lines: List[str], side: str, rules: EntryRules) -> str:
    """Evaluate each setup once. Only report labels for completed setups."""
    if not rules or isinstance(rules[0], Condition):
        lines.append(f"        {side} = {_render_and(rules)}")
        return _reasons_literal(rules)
    lines.append(f"        {side} = False")
    lines.append(f"        {side}_reasons = []")
    for _, conds in _entry_groups(rules):
        lines.append(f"        if {_render_and(conds)}:")
        lines.append(f"            {side} = True")
        lines.append(f"            {side}_reasons.extend({_reasons_literal(conds)})")
    return f"{side}_reasons"


def _schema_type_for(value) -> str:
    """parameter_schema type tag for a literal config default."""
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    return "str"


def _shipped_premium_schema() -> Dict[str, Any]:
    """The hand-curated `premium_momentum` parameter_schema, or {} if the
    registry is unavailable (host-only contexts). Empty is the SAFE direction:
    every numeric key then compiles pinned rather than unbounded."""
    try:
        from app.strategies.base import get_registry
        reg = get_registry()
        if reg.get("premium_momentum") is None:
            reg.auto_discover()
        return dict(reg.get("premium_momentum").parameter_schema or {})
    except Exception:
        return {}


def premium_param_schema_entry(key: str, value: Any) -> Dict[str, Any]:
    """The `parameter_schema` entry for one authored premium-trigger key.

    Three outcomes, in order:

      1. **Sizing / risk knob** (`optimizer.NON_ALPHA_PARAM_NAMES`) -> pinned.
         Every rupee objective is monotonic in `lots`, so leaving it searchable
         makes the optimizer a leverage maximizer. A user hit exactly this on
         2026-07-29: `lots` was tuned to 100 (the invented range ceiling, which
         happens to equal `PremiumTriggerConfig.lots`'s `le=100`), inflating the
         reported account curve 50x over their configured 2 lots.

      2. **Curated bounds exist on the shipped `premium_momentum` plugin** ->
         copy its `min`/`max`. DERIVED, never hardcoded, so the authored plugin
         cannot drift away from the ranges the shipped one considers sane.

      3. **No curated bounds** -> pinned. Refusing to search is honest; inventing
         a range is not. The old bare `{type, default}` let `_suggest`
         substitute `[0,100]` for an int and `[0.0,1.0]` for a float, which is
         how the user's run produced `trail_y_pct=78` and `lazy_trail_y_pct=97`.

    A pinned param is NOT dropped — it keeps its declared default and still
    reaches the engine. It simply stops being a search dimension.
    """
    from app.optimizer import NON_ALPHA_PARAM_NAMES

    entry: Dict[str, Any] = {"type": _schema_type_for(value), "default": value}
    if entry["type"] == "str":
        return entry
    if entry["type"] == "bool":
        # A bool's domain is exhaustive — there is no range to invent.
        return entry
    if key in NON_ALPHA_PARAM_NAMES:
        entry["fixed"] = value
        return entry
    shipped = _shipped_premium_schema().get(key) or {}
    if shipped.get("min") is not None and shipped.get("max") is not None:
        # The shipped plugin types these knobs float; an authored spec may have
        # written an integral literal ("15" not "15.0"). Coerce the bounds to the
        # entry's own type so the schema is internally consistent.
        cast = int if entry["type"] == "int" else float
        entry["min"] = cast(shipped["min"])
        entry["max"] = cast(shipped["max"])
        return entry
    entry["fixed"] = value
    return entry


def _premium_entry_literal(key: str, value: Any) -> str:
    """Render one premium_trigger schema entry as source, keys in a stable order."""
    entry = premium_param_schema_entry(key, value)
    parts = [f'"type": {entry["type"]!r}']
    for opt in ("min", "max", "fixed"):
        if opt in entry:
            parts.append(f'"{opt}": {entry[opt]!r}')
    parts.append(f'"default": {entry["default"]!r}')
    return "{" + ", ".join(parts) + "}"


def compile_spec(spec: StrategySpec) -> str:
    """Validate, then return source for a StrategyBase subclass.

    Raises ValueError (joined errors) if the spec is invalid."""
    errors = validate_spec(spec)
    if errors:
        raise ValueError("invalid strategy spec:\n- " + "\n- ".join(errors))

    class_name = _pascal_case(spec.id)
    required = _required_columns(spec)
    exit_kwargs = _exit_kwargs(spec)

    lines: List[str] = []
    lines.append("# AUTO-GENERATED by the strategy authoring compiler. Safe to edit, but re-installing")
    lines.append("# from the spec will overwrite. is_builtin=False marks this a custom plugin.")
    lines.append("from __future__ import annotations")
    lines.append("import pandas as pd")
    lines.append("from app.strategies.base import StrategyBase, Signal")
    lines.append("")
    lines.append("")
    lines.append(f"class {class_name}(StrategyBase):")
    lines.append(f"    id = {spec.id!r}")
    lines.append(f"    name = {spec.name!r}")
    lines.append(f"    version = {spec.version!r}")
    lines.append(f"    description = {spec.description!r}")
    lines.append("    is_builtin = False")
    lines.append(f"    supported_instruments = {list(spec.supported_instruments)!r}")
    lines.append(f"    supported_modes = {list(spec.supported_modes)!r}")
    lines.append(f"    supported_timeframes = {list(spec.supported_timeframes)!r}")
    # Declared structural features must survive into the installed plugin so the
    # engine materializes their columns at backtest/live time (else the strategy
    # references columns that never get computed and silently never fires).
    if spec.required_features:
        lines.append(f"    required_features = {list(spec.required_features)!r}")
    # Same for warehouse-backed columns — without this line on the installed
    # class, attach_required_data never runs for it and every read is NaN.
    if spec.required_data:
        lines.append(f"    required_data = {list(spec.required_data)!r}")
    # cooldown_bars is declared in the schema (the engine handles cooldown; the
    # generated evaluate() does NOT, mirroring builtins).
    schema_src = _param_schema_literal(spec)
    if spec.cooldown_bars:
        # inject cooldown_bars into the schema dict source
        if schema_src == "{}":
            schema_src = (
                "{\n"
                f'        "cooldown_bars": {{"type": "int", "default": {spec.cooldown_bars!r}}},\n'
                "    }"
            )
        else:
            schema_src = schema_src.rstrip()
            assert schema_src.endswith("}")
            schema_src = (
                schema_src[: -len("\n    }")]
                + f'\n        "cooldown_bars": {{"type": "int", "default": {spec.cooldown_bars!r}}},'
                + "\n    }"
            )
    # A premium-trigger strategy declares its config as parameter_schema
    # DEFAULTS. That is not cosmetic: `is_premium_trigger_strategy` reads a
    # strategy's declared defaults, and it is the single predicate every runtime
    # path routes on (Track B in the evaluator, the optimizer's five decision
    # points, the coverage preflight). Emitting the config anywhere else would
    # produce a plugin that looks configured and is never routed.
    if spec.premium_trigger:
        _nl_indent = "\n        "
        _close = "\n    }"
        # Each entry carries curated bounds or an explicit pin — see
        # `premium_param_schema_entry`. A bare {type, default} let the optimizer
        # invent a range and tune position size.
        _pt_entries = "".join(
            f'{_nl_indent}{k!r}: {_premium_entry_literal(k, v)},'
            for k, v in spec.premium_trigger.items() if v is not None
        )
        if schema_src == "{}":
            schema_src = "{" + _pt_entries + _close
        else:
            schema_src = schema_src.rstrip()
            assert schema_src.endswith("}")
            schema_src = schema_src[: -len(_close)] + _pt_entries + _close

    lines.append(f"    parameter_schema = {schema_src}")
    lines.append("")

    if spec.premium_trigger:
        # Deliberately INERT — mirrors the shipped premium_momentum plugin.
        # Track B (the premium session engine) replaces evaluate() entirely for a
        # premium-native strategy, so anything returned here is dead code. A
        # plausible-looking evaluate would be a lie about what actually runs, and
        # validate_spec refuses entry conditions alongside a config for the same
        # reason.
        lines.append("    def evaluate(self, row: pd.Series, prev: pd.Series, params, ctx) -> Signal:")
        lines.append('        """Inert by design: this strategy is premium-native, so the premium')
        lines.append("        session engine (Track B) decides entries and this method is never")
        lines.append("        called. Do NOT 'fix' it into a real evaluate — that would create a")
        lines.append('        second, silently-ignored decision path."""')
        lines.append('        return Signal(direction="NONE", blockers=["premium-native: driven by the premium session engine"])')
        return "\n".join(lines) + "\n"

    lines.append("    def evaluate(self, row: pd.Series, prev: pd.Series, params, ctx) -> Signal:")
    # Emit with double-quoted column literals (each already whitelist-validated)
    # to match the documented generated-code shape.
    required_src = "[" + ", ".join(f'"{col}"' for col in required) + "]"
    lines.append(f"        required = {required_src}")
    lines.append("        if any(pd.isna(row.get(k)) for k in required):")
    lines.append('            return Signal(direction="NONE", blockers=["indicators warming up"])')
    lines.append("")
    ce_reasons = _emit_entry(lines, "ce", spec.entry_ce)
    pe_reasons = _emit_entry(lines, "pe", spec.entry_pe)
    lines.append("")
    lines.append('        direction = "NONE"')
    lines.append("        reasons = []")
    lines.append("        if ce and not pe:")
    lines.append('            direction = "CE"')
    lines.append(f"            reasons = {ce_reasons}")
    lines.append("        elif pe and not ce:")
    lines.append('            direction = "PE"')
    lines.append(f"            reasons = {pe_reasons}")
    lines.append("")
    lines.append("        blockers = []")
    if spec.gate_skip_regimes:
        skip = tuple(spec.gate_skip_regimes)
        lines.append('        if direction != "NONE":')
        lines.append('            regime = row.get("regime", "UNKNOWN")')
        lines.append(f"            if regime in {skip!r}:")
        lines.append('                blockers.append("regime " + str(regime))')
    lines.append("")
    lines.append("        return Signal(")
    lines.append("            direction=direction,")
    lines.append('            score=100 if direction != "NONE" else 0,')
    lines.append("            reasons=reasons,")
    lines.append("            blockers=blockers,")
    for kw in exit_kwargs:
        lines.append(f"            {kw},")
    lines.append("        )")
    lines.append("")

    return "\n".join(lines)
