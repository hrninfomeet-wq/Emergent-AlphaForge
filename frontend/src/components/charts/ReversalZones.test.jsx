import React,{act} from "react";
import {createRoot} from "react-dom/client";
import ReversalZones,{ReversalZoneSummary,useReversalZones,ReversalZonesPrimitive} from "./ReversalZones";
import { chartApi } from "../../lib/chartApi";
jest.mock("../../lib/chartApi",()=>({chartApi:{history:jest.fn()}}));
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
beforeEach(()=>{globalThis.IS_REACT_ACT_ENVIRONMENT=true;container=document.createElement("div");document.body.append(container);root=createRoot(container);chartApi.history.mockReset();});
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
