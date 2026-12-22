import React, { act } from "react";
import {createRoot} from "react-dom/client";
import ResearchSignalCallouts, {activeCallouts, ResearchCalloutPrimitive} from "./ResearchSignalCallouts";
import StrategyResultsPane, {performanceRows} from "./StrategyResultsPane";

const open=Date.parse("2026-11-27T09:15:00+05:30")/1000, now=(open+330)*1000;
const row={id:"pe",strategy_id:"sweep",strategy_name:"Sweep",direction:"PE",origin:"observed",session:"2026-11-27",
  status:"active", entry:100, stop:104, target:94, source_time:open+60, decision_time:open+120, deadline:open+1200};
const bars=[{time:open, low:92, high:106}, {time:open+300, low:97, high:103}];

test("a 1m put decision anchors to its 5m candle and ignores pre-decision 5m extremes", () => {
  const touched=new Set();
  const labels=activeCallouts([row],bars,"5m",now,null,touched);
  expect(labels).toHaveLength(1); expect(labels[0]).toMatchObject({anchor:open,entry:100,up:false,title:"Buy put · Sweep"});
  expect(labels[0].levels).toMatch(/Entry 100.00.*SL 104.00.*Target 94.00/);
  expect(activeCallouts([row],bars,"5m",now,{ts:(open+324)*1000,last_price:94},touched)).toEqual([]);
  expect(activeCallouts([row],bars,"5m",now,{ts:(open+329)*1000,last_price:101},touched)).toEqual([]);
});

test("gaps, later closed bars, terminal records, stale sessions and elapsed deadlines cannot generate active labels", () => {
  const ce={...row,direction:"CE",stop:96,target:106,source_time:open,decision_time:open+60};
  const run=(r,b,tf="1m")=>activeCallouts([r],b,tf,now,null,new Set());
  expect(run(ce,[{time:open,low:93,high:109}])).toHaveLength(1);
  expect(run(ce,[{time:open},{time:open+60,low:95,high:104}])).toEqual([]);
  expect(run({...ce, status:"target"},bars)).toEqual([]);
  expect(run({...ce,session:"2026-11-26"},bars)).toEqual([]);
  expect(run({...ce,deadline:open+330},bars)).toEqual([]);
  expect(run({...ce,source_time:open+120,decision_time:open+180},bars)).toEqual([]);
});

test("an observed strategy signal keeps one arrow at its candle after hitting a target", () => {
  const touched = new Set();
  const read = (active, receipts, tick) => activeCallouts(active, bars, "5m", now, tick, touched, receipts);
  const arrow = { id: row.id, anchor: open, up: false };
  expect(read([row], [row])).toMatchObject([{ ...arrow, showBox: true }]);
  expect(read([row], [row], { ts: (open + 324) * 1000, last_price: 94 }))
    .toMatchObject([{ ...arrow, showBox: false }]);
  expect(read([], [{ ...row, status: "target" }])).toMatchObject([{ ...arrow, showBox: false }]);
  expect(read([], [{ ...row, status: "retracted" }, { ...row, id: "replay", origin: "replay" }])).toEqual([]);
});

test("primitive renders chart-anchored labels and detaches from the series", async () => {
  globalThis.IS_REACT_ACT_ENVIRONMENT=true;const host=document.createElement("div"),root=createRoot(host);
  const series={attachPrimitive:jest.fn(),detachPrimitive:jest.fn(),priceToCoordinate:price=>180-price};
  await act(async()=>root.render(<ResearchSignalCallouts rows={[row]} bars={bars} timeframe="5m" now={now} series={series} />));
  const primitive=series.attachPrimitive.mock.calls[0][0]; expect(primitive).toBeInstanceOf(ResearchCalloutPrimitive);
  const timeToCoordinate=jest.fn(()=>120);
  primitive.attached({chart:{timeScale:()=>({timeToCoordinate})},series,requestUpdate(){}});
  const ctx=Object.fromEntries(["save","restore","fillRect","strokeRect","beginPath","moveTo","lineTo","stroke","fillText","closePath","fill"].map(k=>[k,jest.fn()]));
  ctx.measureText=s=>({width:s.length*5});
  const draw=()=>primitive.draw({useMediaCoordinateSpace:fn=>fn({context:ctx,mediaSize:{width:400,height:250}})});
  const alphas=[];
  ctx.fillRect.mockImplementation(()=>alphas.push(ctx.globalAlpha));
  draw();
  expect(timeToCoordinate).toHaveBeenCalledWith(open);
  expect(ctx.fillText.mock.calls.map(call=>call[0])).toEqual(["Buy put · Sweep",expect.stringContaining("Target 94.00")]);
  expect(alphas[0]).toBeCloseTo(.45);
  expect(ctx.moveTo).toHaveBeenLastCalledWith(120,70); // Above the 5m candle's high.
  expect(ctx.lineTo).toHaveBeenLastCalledWith(125,64);

  const call={...row,id:"ce",direction:"CE",stop:96,target:106};
  const minuteBars=[{time:open+60,low:99,high:104},{time:open+120,low:98,high:102}];
  await act(async()=>root.render(<ResearchSignalCallouts rows={[call]} bars={minuteBars} timeframe="1m" now={now}
    series={series} showBoxes={false} transparency={70} />));
  ctx.fillText.mockClear(); ctx.fillRect.mockClear(); ctx.fill.mockClear(); draw();
  expect(timeToCoordinate).toHaveBeenLastCalledWith(open+60);
  expect(ctx.moveTo).toHaveBeenLastCalledWith(120,85); // Below the 1m candle's low.
  expect(ctx.lineTo).toHaveBeenLastCalledWith(125,91);
  expect(ctx.fill).toHaveBeenCalledTimes(1);
  expect(ctx.fillText).not.toHaveBeenCalled();
  expect(ctx.fillRect).not.toHaveBeenCalled();
  await act(async()=>root.render(<ResearchSignalCallouts rows={[call]} bars={minuteBars} timeframe="1m" now={now}
    series={series} transparency={70} />));
  draw();
  expect(alphas.at(-2)).toBeCloseTo(.3);
  expect(alphas.at(-1)).toBe(1);
  await act(async()=>root.render(<ResearchSignalCallouts rows={[]} bars={bars} timeframe="5m" now={now} series={series} />));
  expect(primitive.rows).toEqual([]); expect(host.textContent).toBe("");
  await act(async()=>root.unmount()); expect(series.detachPrimitive).toHaveBeenCalledWith(primitive);
});

test("ledger displays timestamps, directions and outcomes and separates observed from replay performance", async () => {
  const summary=[{strategy_id:"sweep",origin:"replay",status:"target",count:1,net_points:6},
    {strategy_id:"sweep",origin:"observed",status:"stop",count:1,net_points:-4},
    {strategy_id:"sweep",origin:"observed",status:"ambiguous",count:1,net_points:0}];
  expect(performanceRows(summary).map(r=>[r.origin,r.scored,r.net])).toEqual([["observed",1,-4],["replay",1,6]]);
  const ledger={data:{active:[row],records:[{...row,status:"ambiguous",exit_time:open+180}],summary},hasNext:true,nextPage:jest.fn()};
  globalThis.IS_REACT_ACT_ENVIRONMENT=true;const host=document.createElement("div"),root=createRoot(host);
  await act(async()=>root.render(<StrategyResultsPane ledger={ledger} catalog={{strategies:[{id:"sweep",name:"Sweep"}]}} enabled />));
  expect(host.textContent).toContain("Buy put");expect(host.textContent).toContain("94.00");
  const click=label=>act(async()=>[...host.querySelectorAll("button")].find(el=>el.textContent===label).click());
  await click("Ledger"); expect(host.textContent).toContain("Both levels touched"); await click("Older signals"); expect(ledger.nextPage).toHaveBeenCalled();
  await click("Performance"); expect(host.textContent).toContain("Replay");expect(host.textContent).toContain("Observed");expect(host.textContent).toContain("−4.00".replace("−","-"));
  await act(async()=>root.unmount());
});
