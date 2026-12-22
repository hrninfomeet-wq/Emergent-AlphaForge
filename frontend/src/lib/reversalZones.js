import { normalizeBars } from "./chartModel.js";

// Research-only chart overlay. No order, account, signal journal or strategy coupling.
export const REVERSAL_ID = "reversal-zones";
export const DURATIONS = Object.freeze({"1m":60,"3m":180,"5m":300,"15m":900,"30m":1800,"1h":3600});
const IST = 19800, DAY = 86400, OPEN = 555 * 60, CLOSE = 915 * 60;
export const sessionDay = time => Number.isSafeInteger(time) ? Math.floor((time + IST) / DAY) : null;
export const sessionMidnight = day => day * DAY - IST;
export const reversalSupported = (instrument, timeframe) =>
  instrument?.kind === "index" && ["NSE_INDEX|Nifty 50", "BSE_INDEX|SENSEX"].includes(instrument.instrument_key)
  && Boolean(DURATIONS[timeframe]);
const median = values => {
  const xs = [...values].sort((a,b)=>a-b);
  if (!xs.length) return null;
  const i = Math.floor(xs.length / 2);
  return xs.length % 2 ? xs[i] : (xs[i-1] + xs[i]) / 2;
};
const ema = (rows, period) => {
  if (rows.length < period) return null;
  let value = rows.slice(0, period).reduce((n,b)=>n+b.close,0)/period;
  for (let i=period;i<rows.length;i++) value += 2/(period+1)*(rows[i].close-value);
  return value;
};
const level = (price,label,family) => ({price,label,family});
export function pivotLevels({high:h,low:l,close:c}) {
  const p=(h+l+c)/3, r=h-l;
  return [
    level(p,"Pivot","pivot"),level(2*p-h,"S1","pivot"),level(p-r,"S2","pivot"),
    level(l-2*(h-p),"S3","pivot"),level(2*p-l,"R1","pivot"),level(p+r,"R2","pivot"),
    level(h+2*(p-l),"R3","pivot"),
    ...[.618,1.618].flatMap(k=>[level(p-k*r,`Fib −${k}`,"pivot"),level(p+k*r,`Fib +${k}`,"pivot")]),
  ];
}
const fmt = x=>Number(x.toFixed(2));
export function clusterLevels(candidates, tolerance, reference, roundStep) {
  if (!(tolerance > 0 && Number.isFinite(reference))) return [];
  const valid=candidates.filter(x=>Number.isFinite(x.price)&&x.price>0);
  // Round levels corroborate existing estimates; don't flood the chart with every strike.
  const roundNumbers=new Set(valid.map(x=>Math.round(x.price/roundStep)*roundStep));
  for (const value of roundNumbers) {
    if (valid.some(x=>Math.abs(x.price-value)<=tolerance)) valid.push(level(value,`Round ${value}`,"round"));
  }
  const distinct=[...new Map(valid.map(x=>[`${x.family}/${x.price}/${x.label}`,x])).values()].sort((a,b)=>a.price-b.price);
  const groups=[];
  for (const item of distinct) {
    const group=groups.at(-1);
    if (group && item.price-group[0].price<=2*tolerance && item.price-group.at(-1).price<=tolerance) group.push(item);
    else groups.push([item]);
  }
  return groups.map(group=>{
    const families=[...new Set(group.map(x=>x.family))];
    const center=median(group.map(x=>x.price));
    const low=group[0].price-tolerance*.25, high=group.at(-1).price+tolerance*.25;
    return {low,high,center,grade:families.length>=3?"A":families.length===2?"B":"C",
      side: reference<low?"resistance":reference>high?"support":"watch",
      labels:group.map(x=>x.label),families,dynamic:families.includes("range"),
      key:group.map(x=>x.label).join("|")};
  });
}
function nearestZones(zones, ref) {
  const nearest = xs=>[...xs].sort((a,b)=>Math.abs(a.center-ref)-Math.abs(b.center-ref)).slice(0,3);
  const selected=[...nearest(zones.filter(x=>x.side==="support")),...nearest(zones.filter(x=>x.side==="resistance")),...zones.filter(x=>x.side==="watch").slice(0,1)];
  for (const side of ["support","resistance"]) {
    const strong=nearest(zones.filter(x=>x.side===side && x.grade==="A"))[0];
    if(strong && !selected.includes(strong)) selected.push(strong);
  }
  return selected.sort((a,b)=>b.center-a.center);
}
export function computeReversalZones({bars:raw,daily:rawDaily,instrument,timeframe,cutoffMs,params={}}) {
  const blank = warning=>({zones:[],events:[],warning});
  if (!reversalSupported(instrument,timeframe)) return blank("Choose a NIFTY or SENSEX intraday chart.");
  const period=Number(params.period??20), multiplier=Number(params.multiplier??1.382);
  if(!Number.isInteger(period)||period<5||period>60||!Number.isFinite(multiplier)||multiplier<.5||multiplier>3)
    return blank("Use a 5–60 session range period and 0.5–3 multiplier.");
  if(!Number.isFinite(cutoffMs)) return blank("No valid chart cursor.");
  const duration=DURATIONS[timeframe], cutoff=cutoffMs/1000;
  const visible=normalizeBars(raw).filter(b=>b.time<=cutoff);
  if(!visible.length) return blank("Waiting for chart candles.");
  const day=sessionDay(visible.at(-1).time), start=sessionMidnight(day)+OPEN;
  const end=sessionMidnight(day)+CLOSE;
  const daily=normalizeBars(rawDaily).filter(b=>sessionDay(b.time)<day);
  // One daily observation per IST date, never use the forming/current daily candle.
  const historical=[...new Map(daily.map(b=>[sessionDay(b.time),b])).values()];
  const prior=historical.at(-1);
  if(!prior||day-sessionDay(prior.time)>7) return blank("Prior daily history unavailable.");
  if(historical.length<period) return blank("Not enough preceding daily candles for range warm-up.");
  const typical=median(historical.slice(-period).map(b=>b.high-b.low));
  if(!(typical>0)) return blank("Historical daily range unavailable.");
  const tolerance=typical*.10, roundStep=instrument.instrument_key.startsWith("NSE")?50:100;
  const base=pivotLevels(prior);
  for(const p of [34,36]) {
    const x=ema(historical,p);
    if(x!==null) base.push(level(x,`EMA${p}`,"ema"));
  }
  const bars=visible.filter(b=>sessionDay(b.time)===day&&b.time>=start&&b.time+duration<=Math.min(cutoff,end));
  const complete=bars.length>0 && bars.every((b,i)=>b.time===start+i*duration);
  const warnings=[];
  if(!complete) warnings.push("Session opening or minute coverage incomplete; dynamic projections and cues suppressed.");
  if(historical.length<108) warnings.push("EMA warm-up limited; use with caution.");
  const candidates=(high,low)=>[...base,...(high!==null&&low!==null?[
    level(high-multiplier*typical,`Range −${multiplier}`,"range"),
    level(low+multiplier*typical,`Range +${multiplier}`,"range")]:[])];
  let high=null,low=null,prev=null;
  const events=[],pending={support:null,resistance:null},seen=new Set();
  if(complete) for(const b of bars) {
    // Evaluate using only extrema of preceding closed bars; current extrema become
    // known after this step. Freeze each touched zone for its outcome.
    if(prev) {
      const zones=clusterLevels(candidates(high,low),tolerance,prev.close,roundStep);
      for(const side of ["support","resistance"]) {
        const support=side==="support";
        const current=pending[side];
        if(current){
          const z=current.zone;
          const fail=support?b.close<z.low:b.close>z.high;
          const confirm=support?b.close>Math.max(z.high,prev.high):b.close<Math.min(z.low,prev.low);
          if(fail||confirm){
            events.push({time:b.time,side,kind:fail?"invalidated":"reclaim",price:support?b.low:b.high,zone:z});
            pending[side]=null;
          }
        }else{
          const eligible=zones.filter(z=>z.side===side && (support?b.low<=z.high&&b.high>=z.low:b.high>=z.low&&b.low<=z.high) &&
            !seen.has(`${side}/${z.key}`));
          eligible.sort((a,b)=>a.grade.localeCompare(b.grade)||Math.abs(a.center-prev.close)-Math.abs(b.center-prev.close));
          const z=eligible[0];
          if(z){
            seen.add(`${side}/${z.key}`);
            const failed=support?b.close<z.low:b.close>z.high;
            events.push({time:b.time,side,kind:failed?"invalidated":"watch",price:support?b.low:b.high,zone:z});
            if(!failed) pending[side]={zone:z};
          }
        }
      }
    }
    high=high===null?b.high:Math.max(high,b.high);low=low===null?b.low:Math.min(low,b.low);prev=b;
  }
  const last=bars.at(-1);
  const reference=last?.close??prior.close;
  const zones=nearestZones(clusterLevels(candidates(complete?high:null,complete?low:null),tolerance,reference,roundStep),reference)
    .map(z=>({...z,low:fmt(z.low),high:fmt(z.high),center:fmt(z.center),start:z.dynamic?last?.time:visible.find(b=>sessionDay(b.time)===day)?.time}));
  return {zones,events:events.slice(-30),warning:warnings.join(" "),session:day,priorDay:sessionDay(prior.time),
    asOf:last?last.time+duration:null,typical:fmt(typical),complete,period,multiplier,
    active:pending,source:"Archived daily candles; not certified official closes."};
}
