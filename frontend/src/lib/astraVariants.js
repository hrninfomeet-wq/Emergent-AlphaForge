// The index is the observation's subject. The SENSEX cash basket uses NSE
// quotes, but its options must still pass the existing BSE contract checks.
export const LOCAL_STRATEGIES = ["S1", "S2", "S4"];
export const strategyNames = {
  S1: "Straddle VWAP", S2: "AVWAP and falling OI", S3: "Expiry CHoCH gamma",
  S4: "Theta seller trap", S5: "50% premium breakout", S6: "Heavyweight divergence",
  S7: "Adaptive Reversal",
};

export function validObservationBasis(mode, symbol, strategy, variant) {
  if (mode === "strict") return variant === undefined;
  if (mode !== "local_ws_v1") return false;
  if (strategy === "S6") {
    if (variant === "daily_cash_v1") return symbol === "NIFTY" || symbol === "SENSEX";
    return symbol === "SENSEX" && variant === "fixed_cash_v1";
  }
  if (variant === undefined) return LOCAL_STRATEGIES.includes(strategy);
  return strategy === "S2" && variant === "preopen_cycle_v1";
}

export function variantLabel(variant) {
  if (variant === "daily_cash_v1") return "Daily NSE cash";
  if (variant === "fixed_cash_v1") return "Fixed NSE cash";
  if (variant === "preopen_cycle_v1") return "Prior days + WS";
  return "";
}

export function observationSource(event) {
  if (event.mode === "shadow") return "Shadow study";
  if (event.mode !== "local_ws_v1") return "Strict";
  const label = variantLabel(event.variant);
  return label ? "Study · " + label : "Local WS";
}
