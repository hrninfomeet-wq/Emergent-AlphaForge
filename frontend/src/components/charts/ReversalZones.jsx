import { useEffect, useLayoutEffect, useMemo, useState } from "react";
import { chartApi } from "../../lib/chartApi";
import { closedZoneCandle, computeReversalZones, DURATIONS, nextZoneSession, REVERSAL_ID,
  reversalSupported, sessionDay, sessionMidnight, spotBounds } from "../../lib/reversalZones";
import { chartInk, chartPalette } from "./chartTheme";
import "./reversalZones.css";

const colors={support:"#34d399",resistance:"#f87171",watch:"#fbbf24"};
const price=x=>Number(x).toLocaleString("en-IN",{minimumFractionDigits:2,maximumFractionDigits:2});
const date=seconds=>new Date(seconds*1000).toLocaleDateString("en-IN",{timeZone:"Asia/Kolkata"});
const time=seconds=>new Date(seconds*1000).toLocaleTimeString("en-IN",{timeZone:"Asia/Kolkata",hour:"2-digit",minute:"2-digit",hour12:false});
const sessionLabel=day=>new Date(sessionMidnight(day)*1000).toLocaleDateString("en-IN",
  {timeZone:"Asia/Kolkata",day:"numeric",month:"short",year:"numeric"});
export function useReversalZones({instrument,timeframe,bars,configs,now,replay,hours,historyOnly=false}) {
  const config=configs?.find(x=>x.id===REVERSAL_ID&&x.enabled);
  const enabled=Boolean(config);
  const replaying=replay?.mode==="replaying";
  const cursor=replaying?replay.frame?.clock_ms:now;
  const replayReady=Number.isSafeInteger(cursor) && cursor>0 && cursor<=now &&
    (replay?.mode==="live" || (replaying && !replay.loading && !replay.error &&
      Number.isSafeInteger(replay.cursor) && replay.frame?.cursor===replay.cursor &&
      cursor>replay.cursor*1000 && cursor<=(replay.cursor+DURATIONS[timeframe])*1000));
  const anchor=enabled && replayReady ? bars?.findLast(b=>b.time*1000<=cursor) : null;
  const day=anchor && (!replaying || sessionDay(anchor.time)===sessionDay(replay.cursor))
    ? sessionDay(anchor.time) : null;
  // All supported intervals close on whole minutes. Live wall-clock seconds
  // alone cannot produce a new cue.
  const through=Math.floor(cursor/60000)*60000;
  const supported=enabled&&reversalSupported(instrument,timeframe)&&replayReady&&day!==null;
  const {start,close}=supported?spotBounds(day,hours):{};
  const preview=supported && !historyOnly && !replaying && through>=close*1000;
  const key=instrument?.instrument_key, requestKey=supported?`${key}/${day}/${preview?close:"session"}`:"";
  const [history,setHistory]=useState(null);
  useEffect(()=>{
    if(!requestKey)return undefined;
    const controller=new AbortController();
    const {signal}=controller;
    let timer,attempt=0;
    const historyFor=async (timeframe,before,limit)=>{
      const data=await chartApi.history(key,timeframe,{before,limit,signal});
      if(data.instrument?.instrument_key!==key||data.timeframe!==timeframe||!Array.isArray(data.bars))
        throw new Error("Mismatched zone history");
      return data;
    };
    const load=async ()=>{
      let error="Daily history could not be loaded.";
      try {
        const daily=await historyFor("1d",sessionMidnight(day),180);
        if(signal.aborted)return;
        const result={requestKey,bars:daily.bars,source:daily.source};
        if(preview){
          error="Next trading session unavailable. Check the exchange calendar.";
          const session=await nextZoneSession(day,year=>chartApi.calendar(year,{signal}));
          if(signal.aborted)return;
          if(!session)throw new Error(error);
          error=`Waiting for complete ${sessionLabel(day)} candles to calculate ${sessionLabel(session)} zones.`;
          const tape=await historyFor("1m",close,(close-start)/60);
          const candle=closedZoneCandle(day,tape.bars,tape.session_hours);
          if(!candle)throw new Error(error);
          result.preview={session,candle};
        }
        if(!signal.aborted)setHistory(result);
      } catch {
        if(signal.aborted)return;
        setHistory({requestKey,error});
        // The last bar may still be sealing when a chart crosses the close.
        const delay=[20000,65000,310000][attempt++];
        if(preview && delay)timer=setTimeout(load,delay);
      }
    };
    load();
    return ()=>{clearTimeout(timer);controller.abort();};
  },[requestKey,key,day,preview,close,start]);
  return useMemo(()=>{
    if(!enabled)return null;
    if(!reversalSupported(instrument,timeframe))return {zones:[],events:[],warning:"Adaptive Reversal Zones supports NIFTY and SENSEX intraday charts."};
    if(!replayReady||day===null)return {zones:[],events:[],warning:"Waiting for a valid chart cursor."};
    if(history?.requestKey!==requestKey)return {zones:[],events:[],warning:"Loading preceding daily history…"};
    if(history.error)return {zones:[],events:[],warning:history.error};
    return {...computeReversalZones({bars,daily:history.bars,instrument,timeframe,cutoffMs:through,params:config.params,
      hours,preview:history.preview}),
      archiveSource:history.source};
  },[enabled,config,instrument,timeframe,bars,through,replayReady,day,requestKey,history,hours]);
}

export function ReversalZoneSummary({model}) {
  if(!model)return null;
  const {zones,events,warning,asOf,priorDay,typical,multiplier}=model;
  return <details className="reversal-zone-summary" aria-label="Adaptive Reversal Zones">
    <summary><strong>Adaptive Reversal Zones</strong> <span>Grade A/B/C · research only</span>
      {model.preview?<span>Preview for {sessionLabel(model.session)} · Based on {sessionLabel(priorDay)}</span>
        :asOf&&<span>As of {date(asOf)} · {time(asOf)} IST</span>}{warning&&<small role="status">{warning}</small>}</summary>
    {model.preview&&<p>Static levels from the completed index session. Range projections and cues start with the new session’s candles.</p>}
    {typical&&<p>Median range {price(typical)} points · projection ×{multiplier} · previous daily candle {date(sessionMidnight(priorDay))}. Archive prices may differ from official closing prints. Grades count distinct formula families, not win probabilities. ○ Watch · ▲/▼ Reclaim · × Invalidated.</p>}
    {!!zones.length&&<div className="reversal-zone-grid">{zones.map(z=>
      <div key={z.key} className={`reversal-zone-card ${z.side}`}><strong>{z.side.toUpperCase()} · {z.grade}</strong>
        <b>{price(z.low)}–{price(z.high)}</b><small>{z.labels.join(" · ")}</small></div>)}</div>}
    {!!events.length&&<p>Latest cue at {time(events.at(-1).decisionMs/1000)} IST · {events.at(-1).side} {events.at(-1).kind} on the {time(events.at(-1).time)} candle. Research only.</p>}
  </details>;
}

// A separate, non-interactive primitive avoids altering S5 markers, order lines,
// drawing persistence, autoscaling or chart click handling.
export class ReversalZonesPrimitive {
  constructor(model,theme){this.model=model;this.theme=theme;this.views=[
    {zOrder:()=>"bottom",renderer:()=>({draw:target=>this.drawZones(target)})},
    {zOrder:()=>"top",renderer:()=>({draw:target=>this.drawEvents(target)})}
  ];}
  attached({chart,series,requestUpdate}){this.chart=chart;this.series=series;requestUpdate();}
  detached(){this.chart=null;this.series=null;}
  paneViews(){return this.views;}
  updateAllViews(){}
  drawZones(target){
    if(!this.chart||!this.series)return;
    target.useMediaCoordinateSpace(({context,mediaSize})=>{
      context.save();context.font="600 10px Inter, system-ui, sans-serif";
      const labels=[];
      for(const z of this.model.zones){
        const y1=this.series.priceToCoordinate(z.high),y2=this.series.priceToCoordinate(z.low);
        const x=this.chart.timeScale().timeToCoordinate(z.start);
        if([y1,y2,x].some(v=>v==null||!Number.isFinite(v)))continue;
        const left=Math.max(0,x),right=mediaSize.width;
        if(left>right||Math.max(y1,y2)<0||Math.min(y1,y2)>mediaSize.height)continue;
        const ink=chartInk(colors[z.side],this.theme),top=Math.min(y1,y2),h=Math.max(2,Math.abs(y2-y1));
        context.fillStyle=ink+(z.grade==="A"?"30":z.grade==="B"?"20":"12");
        context.fillRect(left,top,right-left,h);
        context.strokeStyle=ink+(z.grade==="A"?"cc":"88");context.lineWidth=z.grade==="A"?1.5:1;
        context.setLineDash(z.grade==="C"?[3,4]:[7,3]);
        context.strokeRect(left,top,right-left,h);context.setLineDash([]);
        const label=`${z.side==="watch"?"LEVEL":z.side==="support"?"SUP":"RES"} ${z.grade} · ${price(z.center)}`;
        const y=(y1+y2)/2;
        if(y>=10&&y<=mediaSize.height-10&&!labels.some(v=>Math.abs(v-y)<15)){
          labels.push(y);const width=context.measureText(label).width+10;
          const lx=Math.max(1,right-width-7);context.fillStyle=chartPalette(this.theme).background;
          context.fillRect(lx,y-8,width,16);context.fillStyle=ink;context.fillText(label,lx+5,y+3);
        }
      }
      context.restore();
    });
  }
  drawEvents(target){
    if(!this.chart||!this.series)return;
    target.useMediaCoordinateSpace(({context,mediaSize})=>{
      context.save();context.font="600 10px Inter,system-ui,sans-serif";context.textBaseline="middle";
      for(const e of this.model.events){
        const x=this.chart.timeScale().timeToCoordinate(e.time),p=this.series.priceToCoordinate(e.price);
        if(x==null||p==null||!Number.isFinite(x)||!Number.isFinite(p)||x<0||x>mediaSize.width)continue;
        const y=p+(e.side==="support"?12:-12);if(y<7||y>mediaSize.height-7)continue;
        const ink=chartInk(e.kind==="invalidated"?"#94a3b8":e.kind==="watch"?"#fbbf24":colors[e.side],this.theme);
        context.strokeStyle=ink;context.fillStyle=ink;context.lineWidth=1.5;context.beginPath();
        if(e.kind==="invalidated"){context.moveTo(x-4,y-4);context.lineTo(x+4,y+4);context.moveTo(x+4,y-4);context.lineTo(x-4,y+4);context.stroke();}
        else if(e.kind==="watch"){context.arc(x,y,3.5,0,Math.PI*2);context.stroke();}
        else{const s=e.side==="support"?1:-1;context.moveTo(x,y-5*s);context.lineTo(x-5,y+4*s);context.lineTo(x+5,y+4*s);context.closePath();context.fill();}
      }
      context.restore();
    });
  }
}
export default function ReversalZones({chart,series,model,theme}){
  useLayoutEffect(()=>{
    if(!chart||!series||!model?.zones?.length)return undefined;
    const primitive=new ReversalZonesPrimitive(model,theme);
    try{series.attachPrimitive(primitive);}catch{return undefined;}
    return ()=>{try{series.detachPrimitive(primitive);}catch{ /* chart already disposed */ }};
  },[chart,series,model,theme]);
  return null;
}
