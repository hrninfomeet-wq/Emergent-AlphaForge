import React, { act } from "react";
import { createRoot } from "react-dom/client";
import ChartTile from "./ChartTile";
import { defaultAnalysisSettings } from "../../lib/chartAnalysisSettings";

jest.mock("./ChartCanvas", () => () => <div data-testid="canvas" />);
jest.mock("./AstraExperiments", () => ({ useTestCalls: () => null }));
jest.mock("./useChartData", () => inst => ({ instrument:inst, positions:[], bars:[], warnings:[] }));
jest.mock("./useChartAnalysis", () => ({ __esModule:true, default:() => ({ strategyIds:[] }), useResearchRequest:() => ({}) }));
jest.mock("./useBarReplay", () => () => ({ mode:"live" }));
jest.mock("./OptionSignalJournal", () => ({ useOptionSignalJournal: () => ({ items:[] }) }));

test("quote refreshes leave exactly one paper status and candle canvas per tile", async () => {
  const previousAct = global.IS_REACT_ACT_ENVIRONMENT;
  const original = global.fetch;
  global.IS_REACT_ACT_ENVIRONMENT = true;
  global.fetch = jest.fn(async () => ({ ok:false }));
  const host = document.createElement("div"), root = createRoot(host);
  const instrument = { kind:"option", instrument_key:"BSE_FO|123", symbol:"SENSEX 84000 PE",
    underlying_key:"BSE_INDEX|SENSEX", option_type:"PE", strike:84000, expiry:"2026-12-17" };
  const tile = { instrument, timeframe:"1m", configs:[], analysis:{...defaultAnalysisSettings(), paperOrderFlow:true} };
  try {
    for (let n=0;n<4;n++) {
      await act(async () => root.render(<ChartTile index={0} tile={tile} now={Date.now()+n*1000}
        trading={{}} tradingRows={[]} onActivate={jest.fn()} />));
      expect(host.querySelectorAll(".book-paper-state")).toHaveLength(1);
      expect(host.querySelectorAll('[data-testid="canvas"]')).toHaveLength(1);
    }
  } finally {
    await act(async () => root.unmount());
    global.IS_REACT_ACT_ENVIRONMENT = previousAct;
    global.fetch = original;
  }
});
