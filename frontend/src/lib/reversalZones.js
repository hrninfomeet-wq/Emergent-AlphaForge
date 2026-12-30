import { normalizeBars } from "./chartModel.js";

// Research-only chart overlay. No order, account, signal journal or strategy coupling.
export const REVERSAL_ID = "reversal-zones";
export const DURATIONS = Object.freeze({"1m":60,"3m":180,"5m":300,"15m":900,"30m":1800,"1h":3600});
const IST = 19800, DAY = 86400;
// See backend/app/session_spec.py. Only the original CAS window froze the
// index at 15:15. The regular tape runs through 15:29 from 7 December.
const CAS_DAY = Date.UTC(2026, 7, 3) / 86400000;
const REVISED_DAY = Date.UTC(2026, 11, 7) / 86400000;
export const sessionDay = time => Number.isSafeInteger(time) ? Math.floor((time + IST) / DAY) : null;
export const sessionMidnight = day => day * DAY - IST;
const isoDay = day => new Date(day*DAY*1000).toISOString().slice(0,10);

export function spotBounds(day, hours) {
  const dated = hours?.date === isoDay(day);
  const minute = (value, fallback) => {
    if (!dated || !/^([01]\d|2[0-3]):[0-5]\d$/.test(value)) return fallback;
    return Number(value.slice(0,2))*60 + Number(value.slice(3));
  };
  const open = minute(hours?.open,555), close = minute(hours?.close,930);
  const at = minutes => sessionMidnight(day) + minutes*60;
  return { start:at(open), close:at(close),
    end:at(day >= CAS_DAY && day < REVISED_DAY && open === 555 ? 915 : close) };
}

// The app's exchange calendar includes exceptional weekends and yearly closures.
// Don't label a preview with a guessed weekday when the next year isn't covered.
export async function nextZoneSession(day, readYear) {
  let calendar;
  for (let candidate=day+1; candidate<=day+14; candidate++) {
    const iso = isoDay(candidate), year = Number(iso.slice(0,4));
    if (calendar?.year !== year) calendar = await readYear(year);
    if (calendar?.year !== year || !(calendar.verified_through >= year) ||
        !Array.isArray(calendar.holidays) || !Array.isArray(calendar.special_sessions)) return null;
    if (calendar.special_sessions.some(item=>item.date===iso)) return candidate;
    const weekday = new Date(candidate*DAY*1000).getUTCDay();
    if (weekday>0 && weekday<6 && !calendar.holidays.some(item=>item.date===iso)) return candidate;
  }
  return null;
}

// Daily history can be an aggregate with missing minutes. Require the entire
// dated spot tape for the latest day, even on a compressed chart.
export function closedZoneCandle(day, minutes, hours) {
  if (hours?.date !== isoDay(day)) return null;
  const {start,close} = spotBounds(day,hours);
  const bars = normalizeBars(minutes);
  if (!bars.length || bars.length !== (close-start)/60 ||
      !bars.every((b,i)=>b.time===start+i*60)) return null;
  return {time:sessionMidnight(day), open:bars[0].open, high:Math.max(...bars.map(b=>b.high)),
    low:Math.min(...bars.map(b=>b.low)), close:bars.at(-1).close, volume:null};
}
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
export function computeReversalZones({bars:raw,daily:rawDaily,instrument,timeframe,cutoffMs,params={},hours,preview}) {
  const blank = warning=>({zones:[],events:[],warning});
  if (!reversalSupported(instrument,timeframe)) return blank("Choose a NIFTY or SENSEX intraday chart.");
  const period=Number(params.period??20), multiplier=Number(params.multiplier??1.382);
  if(!Number.isInteger(period)||period<5||period>60||!Number.isFinite(multiplier)||multiplier<.5||multiplier>3)
    return blank("Use a 5–60 session range period and 0.5–3 multiplier.");
  if(!Number.isFinite(cutoffMs)) return blank("No valid chart cursor.");
  const duration=DURATIONS[timeframe], cutoff=cutoffMs/1000;
  const visible=normalizeBars(raw).filter(b=>b.time<=cutoff);
  if(!visible.length) return blank("Waiting for chart candles.");
  const anchor=visible.at(-1), day=sessionDay(anchor.time);
  const {start,end,close}=spotBounds(day,hours);
  const daily=normalizeBars(rawDaily).filter(b=>sessionDay(b.time)<day);
  if (preview) {
    if (cutoff < close || !Number.isInteger(preview.session) || preview.session <= day ||
        preview.candle?.time !== sessionMidnight(day)) return blank("Waiting for the completed session.");
    if (sessionDay(Math.floor(cutoff)) > preview.session ||
        cutoff >= spotBounds(preview.session).close) return blank("Waiting for the latest session's chart candles.");
    daily.push(preview.candle);
  }
  // One daily observation per IST date, never use the forming/current daily candle.
  const historical=[...new Map(daily.map(b=>[sessionDay(b.time),b])).values()].slice(-180);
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
  if (preview) {
    // No extrema, touches or confirmation candles exist yet for the new session.
    // Use a real x-coordinate at the right edge, never a fabricated future bar.
    const zones=nearestZones(clusterLevels(base,tolerance,prior.close,roundStep),prior.close)
      .map(z=>({...z,low:fmt(z.low),high:fmt(z.high),center:fmt(z.center),start:anchor.time}));
    return {preview:true,session:preview.session,priorDay:day,asOf:close,zones,events:[],
      typical:fmt(typical),period,multiplier,complete:false,active:{support:null,resistance:null},
      warning:historical.length<108?"Limited daily history for the EMA.":""};
  }
  // A sorted prefix can still end short of the requested replay clock. Keep the
  // decisions that predate a hole, without inferring how a missing candle traded.
  const expected=cutoff>=end ? Math.ceil((end-start)/duration) : Math.max(0,Math.floor((cutoff-start)/duration));
  const closedAt=b=>Math.min(b.time+duration,end);
  const bars=[];
  for (const b of visible) {
    if (b.time < start) continue;
    if (bars.length >= expected || b.time !== start + bars.length * duration) break;
    bars.push(b);
  }
  const complete=expected>0 && bars.length===expected;
  const warnings=[];
  if(!expected) warnings.push("Waiting for the first completed session candle.");
  else if(!complete) warnings.push("Session data incomplete. Projections and new cues paused at the first gap.");
  if(historical.length<108) warnings.push("Limited daily history for the EMA.");
  const candidates=(high,low)=>[...base,...(high!==null&&low!==null?[
    level(high-multiplier*typical,`Range −${multiplier}`,"range"),
    level(low+multiplier*typical,`Range +${multiplier}`,"range")]:[])];
  let high=null,low=null,prev=null;
  const events=[],pending={support:null,resistance:null},seen=new Set();
  for(const b of bars) {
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
            events.push({time:b.time,decisionMs:closedAt(b)*1000,side,kind:fail?"invalidated":"reclaim",price:support?b.low:b.high,zone:z});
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
            events.push({time:b.time,decisionMs:closedAt(b)*1000,side,kind:failed?"invalidated":"watch",price:support?b.low:b.high,zone:z});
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
    asOf:last?closedAt(last):null,typical:fmt(typical),complete,period,multiplier,
    active:complete?pending:{support:null,resistance:null},source:"Archived daily candles. Closing prints may differ from official closes."};
}
