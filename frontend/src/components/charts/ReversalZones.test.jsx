import React,{act} from "react";
import {createRoot} from "react-dom/client";
import ReversalZones,{ReversalZoneSummary,useReversalZones,ReversalZonesPrimitive} from "./ReversalZones";
import { chartApi } from "../../lib/chartApi";
jest.mock("../../lib/chartApi",()=>({chartApi:{history:jest.fn(),calendar:jest.fn()}}));
let container,root;
const dayStart=Date.parse("2026-12-22T00:00:00+05:30")/1000;
const instrument={instrument_key:"NSE_INDEX|Nifty 50",kind:"index"};
const bars=[{time:dayStart+33300,open:25500,high:25600,low:25400,close:25500}];
const daily=Array.from({length:120},(_,i)=>({time:dayStart-(120-i)*86400,open:25500,high:25650,low:25350,close:25500}));
const configs=[{id:"reversal-zones",enabled:true,params:{period:20,multiplier:1.382}}];
function Harness({enabled=true,...overrides}){
 const model=useReversalZones({instrument,timeframe:"1m",bars,configs:enabled?configs:[],now:(bars[0].time+60)*1000,replay:{mode:"live"},...overrides});
 return <ReversalZoneSummary model={model}/>;
}
beforeEach(()=>{globalThis.IS_REACT_ACT_ENVIRONMENT=true;container=document.createElement("div");document.body.append(container);root=createRoot(container);chartApi.history.mockReset();chartApi.calendar.mockReset();});
afterEach(async()=>{await act(async()=>root.unmount());container.remove();});
test("fetches preceding daily history only when enabled, displays grades and removes cleanly",async()=>{
 chartApi.history.mockResolvedValue({instrument,timeframe:"1d",bars:daily,source:"warehouse"});
 await act(async()=>root.render(<Harness enabled={false}/>));expect(chartApi.history).not.toHaveBeenCalled();
 await act(async()=>root.render(<Harness/>));
 expect(chartApi.history).toHaveBeenCalledWith(instrument.instrument_key,"1d",expect.objectContaining({before:dayStart,limit:180}));
 expect(container.textContent).toContain("Adaptive Reversal Zones");
 expect(container.textContent).toContain("Grade A/B/C");
 expect(container.querySelectorAll(".reversal-zone-card").length).toBeGreaterThan(0);
 await act(async()=>root.render(<Harness enabled={false}/>));expect(container.textContent).toBe("");
});
test("future replay bars cannot select the daily request or cross the current candle boundary",async()=>{
 const cursor=bars[0].time;
 const frame=ms=>({mode:"replaying",cursor,frame:{cursor,clock_ms:ms}});
 const props={bars:[...bars,{...bars[0],time:cursor+86400}],now:(cursor+90000)*1000};
 chartApi.history.mockResolvedValue({instrument,timeframe:"1d",bars:daily,source:"warehouse"});
 await act(async()=>root.render(<Harness {...props} replay={frame((cursor+60)*1000+1)}/>));
 expect(chartApi.history).not.toHaveBeenCalled();
 await act(async()=>root.render(<Harness {...props} replay={frame((cursor+60)*1000)}/>));
 expect(chartApi.history).toHaveBeenCalledWith(instrument.instrument_key,"1d",expect.objectContaining({before:dayStart}));
 expect(container.querySelectorAll(".reversal-zone-card").length).toBeGreaterThan(0);
 await act(async()=>root.render(<Harness {...props} replay={{mode:"picking"}}/>));
 expect(container.querySelectorAll(".reversal-zone-card")).toHaveLength(0);
 expect(chartApi.history).toHaveBeenCalledTimes(1);
});
test("scoped primitive attaches and detaches without an order or marker plugin",async()=>{
 const series={attachPrimitive:jest.fn(),detachPrimitive:jest.fn()},chart={};
 const model={zones:[{center:25250,low:25230,high:25270,side:"support",grade:"A"}],events:[]};
 await act(async()=>root.render(<ReversalZones chart={chart} series={series} model={model} theme="white"/>));
 expect(series.attachPrimitive).toHaveBeenCalledTimes(1);
 const primitive=series.attachPrimitive.mock.calls[0][0];expect(primitive).toBeInstanceOf(ReversalZonesPrimitive);
 await act(async()=>root.render(<ReversalZones chart={chart} series={series} model={null} theme="white"/>));
 expect(series.detachPrimitive).toHaveBeenCalledWith(primitive);
});

const closeDay=Date.parse("2026-12-24T00:00:00+05:30")/1000;
const close=closeDay+930*60;
const tape=Array.from({length:375},(_,i)=>({...bars[0],time:closeDay+(555+i)*60}));
const hours={date:"2026-12-24",open:"09:15",close:"15:30"};
const nextOpen=Date.parse("2026-12-28T09:15:00+05:30")/1000;
function previewMocks(rows=tape){
 chartApi.calendar.mockResolvedValue({year:2026,verified_through:2027,holidays:[{date:"2026-12-25"}],special_sessions:[]});
 chartApi.history.mockImplementation(async(key,timeframe)=>({instrument,timeframe,
   bars:timeframe==="1m"?rows:daily,session_hours:hours,source:"warehouse"}));
}

test("rolls over on the wall clock without a new tick and restores live mode on Monday",async()=>{
 previewMocks();
 const renderAt=(seconds,more={})=>act(async()=>root.render(<Harness now={seconds*1000} bars={tape} hours={hours} {...more}/>));
 await renderAt(close-1);
 expect(chartApi.calendar).not.toHaveBeenCalled();
 expect(container.textContent).not.toContain("Preview");
 await renderAt(close);
 expect(chartApi.history).toHaveBeenCalledWith(instrument.instrument_key,"1m",expect.objectContaining({before:close,limit:375}));
 expect(container.textContent).toContain("Preview for 28 Dec 2026 · Based on 24 Dec 2026");
 expect(container.textContent).not.toContain("Latest cue");
 await renderAt(nextOpen-1);
 expect(chartApi.calendar).toHaveBeenCalledTimes(1);
 await renderAt(nextOpen,{bars:[...tape,{...bars[0],time:nextOpen}]});
 expect(container.textContent).not.toContain("Preview");
 expect(chartApi.history).toHaveBeenLastCalledWith(instrument.instrument_key,"1d",expect.objectContaining({before:nextOpen-555*60}));
});

test("date jump and bar replay at the final candle never request the next session",async()=>{
 previewMocks();
 const cursor=tape.at(-1).time;
 await act(async()=>root.render(<Harness bars={tape} now={close*1000} historyOnly/>));
 expect(container.textContent).toContain("15:30 IST");
 await act(async()=>root.render(<Harness bars={tape} now={nextOpen*1000}
   replay={{mode:"replaying",cursor,frame:{cursor,clock_ms:close*1000}}}/>));
 expect(container.textContent).not.toContain("Preview");
 expect(chartApi.calendar).not.toHaveBeenCalled();
 expect(chartApi.history).toHaveBeenCalledTimes(1);
});

test("missing final minute hides stale zones and retries after sealing",async()=>{
 jest.useFakeTimers();
 try {
   previewMocks(tape.slice(0,-1));
   await act(async()=>root.render(<Harness bars={tape} now={close*1000} hours={hours}/>));
   expect(container.textContent).toContain("Waiting for complete 24 Dec 2026");
   expect(container.querySelectorAll(".reversal-zone-card")).toHaveLength(0);
   previewMocks();
   await act(async()=>jest.advanceTimersByTime(20000));
   expect(container.textContent).toContain("Preview for 28 Dec 2026");
 } finally {jest.useRealTimers();}
});
