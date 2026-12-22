export const ANALYSIS_OVERLAYS = Object.freeze({ support_resistance: "Support / resistance", fvg: "Fair value gaps", order_blocks: "Order blocks", structure_breaks: "Break of structure", change_of_character: "Change of character", displacement: "Displacement", patterns: "Rejection candles", premium_discount: "Premium / discount", volume_imbalance: "Volume imbalance" });
export const DEFAULT_SIGNAL_BOX_TRANSPARENCY = 55;
export const defaultAnalysisSettings = () => ({
  overlays: Object.fromEntries(Object.keys(ANALYSIS_OVERLAYS).map(id => [id, false])),
  forecast: false,
  livePatterns: false,
  premiumSignals: false,
  premiumFlowSignals: false,
  premiumStudy: "pullback",
  premiumStrictChop: false,
  paperOrderFlow: false,
  strategyIds: [],
  showSignalBoxes: true,
  signalBoxTransparency: DEFAULT_SIGNAL_BOX_TRANSPARENCY,
});
const validId = id => typeof id === "string" && /^[a-zA-Z0-9_-]{1,100}$/.test(id);
export function normalizeAnalysisSettings(value) {
  if (value === undefined) return defaultAnalysisSettings();
  if (!value || typeof value !== "object" || Array.isArray(value) || typeof value.forecast !== "boolean" ||
    !value.overlays || typeof value.overlays !== "object" || Array.isArray(value.overlays) ||
    Object.entries(value.overlays).some(([id, enabled]) => !Object.prototype.hasOwnProperty.call(ANALYSIS_OVERLAYS, id) || typeof enabled !== "boolean")) return null;
  const ids = value.strategyIds ?? (value.strategyId === null ? [] : [value.strategyId]);
  if (!Array.isArray(ids) || ids.length > 32 || !ids.every(validId)) return null;
  return {
    overlays: { ...defaultAnalysisSettings().overlays, ...value.overlays },
    forecast: value.forecast,
    livePatterns: value.livePatterns === true,
    premiumSignals: value.premiumSignals === true,
    premiumFlowSignals: value.premiumFlowSignals === true,
    premiumStudy: value.premiumStudy === "flow" ? "flow" : "pullback",
    premiumStrictChop: value.premiumStrictChop === true,
    paperOrderFlow: value.paperOrderFlow === true,
    strategyIds: [...new Set(ids)],
    showSignalBoxes: value.showSignalBoxes !== false,
    signalBoxTransparency: Number.isInteger(value.signalBoxTransparency) && value.signalBoxTransparency >= 0 && value.signalBoxTransparency <= 100
      ? value.signalBoxTransparency : DEFAULT_SIGNAL_BOX_TRANSPARENCY,
  };
}
