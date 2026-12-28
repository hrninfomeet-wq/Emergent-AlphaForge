import { test } from "node:test";
import assert from "node:assert/strict";
import { computeReversalZones, pivotLevels, clusterLevels, sessionMidnight, nextZoneSession, closedZoneCandle } from "../../frontend/src/lib/reversalZones.js";
import { newIndicator, saveIndicatorSettings, readIndicatorSettings } from "../../frontend/src/lib/chartIndicatorConfig.js";
const day=Math.floor((Date.parse("2026-12-22T00:00:00+05:30")/1000+19800)/86400);
const start=sessionMidnight(day)+555*60;
const instrument={instrument_key:"NSE_INDEX|Nifty 50",kind:"index"};
const candle=(time,open,high,low,close)=>({time,open,high,low,close,volume:0});
const daily=Array.from({length:150},(_,i)=>candle(sessionMidnight(day-150+i),25400,25530.6,25269.4,25400));
daily[daily.length-1]=candle(sessionMidnight(day-1),25730.15,25761.15,25532.85,25562.55);
const bars=[
  candle(start,25570,25609.55,25530,25550),
  candle(start+60,25550,25560,25300,25330),
  candle(start+120,25330,25330,25247.85,25260),
  candle(start+180,25260,25340,25251,25335),
  candle(start+240,25335,25400,25320,25390),
];
const run=(overrides={})=>computeReversalZones({bars,daily,instrument,timeframe:"1m",cutoffMs:(start+300)*1000,...overrides});
test("traditional S3 and Fibonacci extension match the documented Dec 22 example",()=>{
  const out=pivotLevels(daily.at(-1));
  assert.ok(Math.abs(out.find(x=>x.label==="S3").price-25248.25)<1e-6);
  assert.ok(Math.abs(out.find(x=>x.label==="Fib −1.618").price-25249.4606)<1e-6);
});
test("A grade requires three distinct source families; pivot and Fib are not independent",()=>{
  const z=clusterLevels([{price:25248,label:"S3",family:"pivot"},{price:25249,label:"Fib",family:"pivot"},{price:25249,label:"Range",family:"range"}],26,25300,50)[0];
  assert.equal(z.grade,"A");assert.deepEqual(new Set(z.families),new Set(["pivot","range","round"]));
  const q=clusterLevels([{price:25248,label:"S3",family:"pivot"},{price:25249,label:"Fib",family:"pivot"}],26,25300,50)[0];
  assert.equal(q.grade,"B");
});
test("future bars and current/future daily history do not change a replay cutoff",()=>{
  const cutoffMs=(start+180)*1000;
  const a=run({bars:bars.slice(0,3),cutoffMs});
  const b=run({bars,cutoffMs,daily:[...daily,candle(sessionMidnight(day),26000,27000,25000,26500),candle(sessionMidnight(day+1),29000,30000,28000,29000)]});
  assert.deepEqual(a,b);
  assert.equal(a.typical,261.2);
  assert.ok(a.zones.some(z=>z.labels.includes("Range −1.382")&&z.low<=25248.57&&z.high>=25248.57));
  assert.equal(a.asOf,start+180);
  assert.ok(a.events.some(e=>e.kind==="watch"&&e.time===start+120&&e.side==="support"));
  const c=run();assert.ok(c.events.some(e=>e.kind==="reclaim"&&e.time===start+180&&e.side==="support"));
});
test("opening gaps suppress dynamic projections and price cues; no cross-instrument overlay",()=>{
  const a=run({bars:bars.slice(1)});assert.equal(a.complete,false);
  assert.ok(a.warning.includes("incomplete"));assert.equal(a.events.length,0);assert.ok(a.zones.every(z=>!z.dynamic));
  assert.equal(run({instrument:{kind:"option",instrument_key:"NSE_FO|123"}}).zones.length,0);
  assert.equal(run({daily:[]}).zones.length,0);
  assert.equal(run({cutoffMs:start*1000,params:{period:0}}).zones.length,0);
});
test("truncated and gapped sessions preserve the known prefix and pause dynamic levels",()=>{
  const prefix=run({bars:bars.slice(0,3),cutoffMs:(start+180)*1000});
  assert.equal(prefix.complete,true);
  assert.ok(prefix.events.length>0);
  for(const sample of [bars.slice(0,3),[...bars.slice(0,3),bars[4]]]){
    const out=run({bars:sample});
    assert.equal(out.complete,false);
    assert.equal(out.asOf,start+180);
    assert.ok(!out.zones.some(z=>z.dynamic));
    assert.deepEqual(out.active,{support:null,resistance:null});
    assert.deepEqual(out.events,prefix.events);
    assert.match(out.warning,/gap/);
  }
  assert.ok(run().events.some(e=>e.kind==="reclaim"&&e.decisionMs===(start+240)*1000));
  assert.deepEqual(run({cutoffMs:(start+240)*1000-1}).events,prefix.events);
});
test("the last regular spot candle depends on the session, excluding auction bars",()=>{
  for(const [iso,minutes] of [["2026-07-31",375],["2026-08-03",360]]){
    const shift=Date.parse(iso+"T09:15:00+05:30")/1000-start;
    const open=start+shift;
    const prior=daily.map(b=>({...b,time:b.time+shift}));
    const full=Array.from({length:375},(_,i)=>candle(open+i*60,25500,25520,25480,25500));
    const result=run({daily:prior,bars:full,cutoffMs:(open+375*60)*1000});
    assert.equal(result.complete,true);
    assert.equal(result.asOf,open+minutes*60);
  }
});
test("indicator is persisted through existing chart config without changing default indicators",()=>{
  const indicator=newIndicator("reversal-zones");
  assert.equal(indicator.params.multiplier,1.382);assert.equal(newIndicator("reversal-zones",[indicator]),null);
  let value;const storage={setItem(k,v){value=v},getItem(){return value}};
  assert.equal(saveIndicatorSettings(storage,[indicator]).ok,true);
  assert.deepEqual(readIndicatorSettings(storage).configs,[indicator]);
});

const istDay = iso => Date.parse(iso+"T00:00:00Z")/86400000;
const holidayCalendar = year => ({year,verified_through:2027,
  holidays:[{date:"2026-12-25"},{date:"2026-11-08"}],special_sessions:[{date:"2026-11-08"}]});

test("next session respects special weekends, closures and year boundaries",async()=>{
  for(const [from,to] of [["2026-12-24","2026-12-28"],["2026-11-06","2026-11-08"],
      ["2026-12-31","2027-01-01"],["2026-12-28","2026-12-29"]]){
    assert.equal(await nextZoneSession(istDay(from),holidayCalendar),istDay(to));
  }
  assert.equal(await nextZoneSession(istDay("2027-12-31"),holidayCalendar),null);
  assert.equal(await nextZoneSession(istDay("2026-12-24"),()=>null),null);
});

test("post-close basis requires the exact tape including the closing minutes",()=>{
  const hours={date:"2026-12-22",open:"09:15",close:"15:30"};
  const full=Array.from({length:375},(_,i)=>candle(start+i*60,25500,25520,25480,25500));
  full[374]=candle(start+374*60,25500,25660,25400,25425);
  const last=closedZoneCandle(day,full,hours);
  assert.deepEqual([last.high,last.low,last.close],[25660,25400,25425]);
  for(const i of [0,27,374])assert.equal(closedZoneCandle(day,full.filter((_,j)=>i!==j),hours),null);
  assert.equal(closedZoneCandle(day,full,{...hours,date:"2026-12-21"}),null);
  const preview={session:day+1,candle:last};
  const close=start+375*60;
  assert.equal(run({bars:full,cutoffMs:close*1000-1,preview}).zones.length,0);
  const out=run({bars:full,cutoffMs:close*1000,preview});
  assert.equal(out.priorDay,day);
  assert.equal(out.session,day+1);
  assert.equal(out.asOf,close);
  assert.ok(out.preview && out.zones.length && out.zones.every(z=>!z.dynamic && z.start===full.at(-1).time));
  assert.deepEqual(out.events,[]);
  const tomorrow=run({bars:[...full,candle(start+86400,25425,25425,25425,25425)],
      cutoffMs:(start+86400)*1000,daily:[...daily,last]});
  assert.deepEqual(out.zones.map(z=>z.center),tomorrow.zones.map(z=>z.center));
  assert.equal(run({bars:full,cutoffMs:(close+86400)*1000,preview}).zones.length,0);
});

test("December 7 cutoff and final shortened candles use the actual close",()=>{
  for(const [iso,minutes] of [["2026-12-04",360],["2026-12-07",375],["2026-12-24",375]]){
    for(const [timeframe,step] of [["1m",1],["5m",5],["30m",30],["1h",60]]){
      const shift=(istDay(iso)-day)*86400;
      const end=start+shift+minutes*60;
      const full=Array.from({length:Math.ceil(minutes/step)},(_,i)=>
        candle(start+shift+i*step*60,25500,25520,25480,25500));
      const args={timeframe,daily:daily.map(b=>({...b,time:b.time+shift})),bars:full};
      const result=run({...args,cutoffMs:end*1000});
      assert.equal(result.complete,true);
      assert.equal(result.asOf,end);
      assert.ok(run({...args,cutoffMs:end*1000-1}).asOf < end);
      assert.ok(result.events.every(e=>e.decisionMs<=end*1000));
    }
  }
});
