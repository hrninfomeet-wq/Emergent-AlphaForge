import { INDEX_SHORTCUTS } from "../components/charts/chartPresentation";

export const PAIR_INDICES = INDEX_SHORTCUTS.filter(index => ["NIFTY", "SENSEX"].includes(index.symbol));
export const sessionDate = now => new Date(now + 330 * 60000).toISOString().slice(0, 10);
export const optionId = option => option ? JSON.stringify([
  option.underlying_key, option.instrument_key, option.expiry, option.strike, option.option_type,
]) : "";

export function validPin(index, option) {
  if (!index || option?.kind !== "option" || option.underlying_key !== index.instrument_key ||
      typeof option.symbol !== "string" || !option.symbol.trim() ||
      option.segment !== index.exchange + "_FO" || option.exchange !== index.exchange ||
      !option.instrument_key?.startsWith?.(option.segment + "|") || !/^[A-Z]+_FO\|\d+$/.test(option.instrument_key) ||
      !Number.isFinite(option.strike) || option.strike <= 0 || !["CE", "PE"].includes(option.option_type) ||
      !/^\d{4}-\d{2}-\d{2}$/.test(option.expiry)) return false;
  const parsed = Date.parse(option.expiry);
  return Number.isFinite(parsed) && new Date(parsed).toISOString().slice(0, 10) === option.expiry;
}

// The chart, the order metadata and the preview are separate responses. Validate
// all three. The broker's exchange code differs from the chart exchange code.
export function matchesOrderContract(option, contract) {
  const index = PAIR_INDICES.find(item => item.instrument_key === option?.underlying_key);
  return validPin(index, option) && optionId(option) === optionId(contract) &&
    contract.underlying === index.symbol && contract.segment === option.segment &&
    (option.lot_size == null || contract.lot_size === option.lot_size);
}

export function matchesPreview(option, preview, mode) {
  const row = preview?.summary;
  const index = PAIR_INDICES.find(item => item.instrument_key === option?.underlying_key);
  return !!preview?.preview_id && !!row && validPin(index, option) &&
    row.mode === mode && row.side === "BUY" && row.instrument === index.symbol &&
    row.instrument_key === option.instrument_key && row.expiry === option.expiry &&
    row.option_type === option.option_type && row.strike_rule?.kind === "DIRECT" &&
    row.strike_rule.price === option.strike;
}
