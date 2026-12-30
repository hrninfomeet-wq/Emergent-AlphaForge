// Part of the existing single-day browser monitor. A new TEST call gets its
// own short-lived context. Only the original monitor may post timing receipts.
"use strict";
const fs = require("node:fs");
const path = require("node:path");

const day = "2026-12-28";
const midnight = Date.parse(day+"T00:00:00+05:30");
const first = midnight + 580*60000 + 22000;
const interval = 300000;
const last = midnight + 870*60000 + 22000;
const specs = {
  NIFTY: { key:"NSE_INDEX|Nifty 50", name:"Nifty 50", venue:"NSE", rule:"failed" },
  SENSEX: { key:"BSE_INDEX|SENSEX", name:"SENSEX", venue:"BSE", rule:"retest" },
};

function expect(ok, reason) {
  if (!ok) throw Error(reason);
}

async function get(route, query) {
  const root = "http://127.0.0.1:8001/api/option-engine/lab/";
  const res = await fetch(root+route+"?"+new URLSearchParams(query), {
    method:"GET", redirect:"error", signal:AbortSignal.timeout(4000), cache:"no-store"
  });
  expect(res.ok, "READ_"+res.status);
  return res.json();
}

async function inspectPair(symbol, read, verify, now = Date.now) {
  const {key, name, venue, rule} = specs[symbol];
  const scope = {symbol,session:day};
  const snapshot = await read("experiments", scope);
  expect(snapshot.status === "ENABLED" && snapshot.observation_only === true &&
    snapshot.session === day && snapshot.symbol === symbol &&
    snapshot.rules.length === 1 && snapshot.rules[0].id === rule &&
    snapshot.rules[0].interval_minutes === 5 && Array.isArray(snapshot.events) &&
    snapshot.events.length <= 1 && snapshot.as_of_ms <= now() && now()-snapshot.as_of_ms < 10000,
    "STALE_OR_WRONG_REGISTRY");
  if (!snapshot.events.length) return {state:"NO_RECORDED_CALL",as_of_ms:snapshot.as_of_ms};
  const [event] = snapshot.events;
  const end = event.evidence_cutoff_ms - 10000;
  const start = end / 1000 - 60;
  const leg = event.instrument_key;
  expect(event.session === day && event.symbol === symbol && event.rule_id === rule &&
    event.id === "forward-setups-v1:"+symbol+":"+day+":"+rule &&
    event.observation_only === true && event.interval_minutes === 5 &&
    end >= first-22000 && end <= last-22000 && end % interval === 0 &&
    event.decision_ms >= end+10250 && event.decision_ms < end+20000 &&
    event.decision_ms <= snapshot.as_of_ms && event.valid_until_ms === event.decision_ms+60000 &&
    ["CE","PE"].includes(event.side) && event.expiry >= day && event.strike > 0 &&
    leg.startsWith(venue+"_FO|") && /^[0-9]+$/.test(leg.split("|")[1]) && leg.split("|").length === 2 &&
    event.contract_key === leg+"|"+event.expiry, "INVALID_EVENT");
  const record = {event_id:event.id, decision_ms:event.decision_ms, valid_until_ms:event.valid_until_ms,
    as_of_ms:snapshot.as_of_ms, contract_key:event.contract_key, side:event.side, strike:event.strike};
  if (now()-end >= 3600000) return {...record,state:"OUTSIDE_BAR_HISTORY"};
  const [spot, option] = await Promise.all([key,leg].map(instrument_key =>
    read("monitor-bars", {...scope,instrument_key})));
  expect(spot.instrument_key === key && option.instrument_key === leg &&
    option.strike === event.strike && option.side === event.side &&
    option.expiry === event.expiry, "WRONG_CONTRACT");
  const candles = data => {
    expect(data.timeframe === "1m" && data.as_of_ms >= event.decision_ms &&
      data.as_of_ms <= now() && now()-data.as_of_ms < 10000, "STALE_BARS");
    const bars = data.bars.filter(b => b.time <= start);
    expect(bars.length && bars.at(-1).time === start &&
      bars.every((b,i) => b.time % 60 === 0 && (!i || bars[i-1].time < b.time) &&
        0 < b.low && b.low <= Math.min(b.open,b.close) && Math.max(b.open,b.close) <= b.high &&
        Number.isFinite(b.high)), "MISSING_SIGNAL_BAR");
    return bars;
  };
  const checked = await verify({snapshot, event_id:event.id, timeframe:"1m",
    index:{instrument:{instrument_key:key,kind:"index",symbol,name,exchange:venue,segment:venue},bars:candles(spot)},
    option:{instrument:{instrument_key:leg,kind:"option",underlying_key:key,expiry:event.expiry,
      symbol:symbol+" "+event.strike+" "+event.side,name:symbol,exchange:venue,segment:venue+"_FO",
      option_type:event.side,strike:event.strike},bars:candles(option)}});
  const panes = [checked.index,checked.option];
  const match = checked.ok && checked.event_id === event.id && checked.symbol === symbol &&
    panes.every(p => p?.clicked && p.time === start && p.label.startsWith("TEST BUY "+event.side));
  const state = !match ? "UNVERIFIED" : panes.some(p => p.price_match !== true) ? "PRICE_MISMATCH" :
    panes.every(p => p.expired === false) ? "BOTH_FRESH" : "BOTH_PAST_OR_MIXED";
  return {...record,state,checked};
}

function start(browser, session, folder, revision) {
  if (session !== day || Date.now() > last+interval) return;
  const log = path.join(folder,"forward.ndjson");
  const {verify} = require("./astra_forward_charts.cjs");
  const complete = new Set();
  function append(row) {
    fs.appendFileSync(log,JSON.stringify({session,at_ms:Date.now(),revision,...row})+"\n");
  }
  if (fs.existsSync(log)) {
    for (const line of fs.readFileSync(log,"utf8").split("\n")) {
      if (!line) continue;
      try {
        const r = JSON.parse(line);
        if (r.session === day && r.revision === revision && r.state === "BOTH_FRESH") complete.add(r.symbol);
      } catch { /* Keep a torn line for review, never count it as a pass. */ }
    }
  }
  append({state:"READY"});
  async function sample(retry=false) {
    if (Date.now() < first || Date.now() > last+interval || !browser.isConnected()) return;
    let failed = false;
    await Promise.all(Object.keys(specs).map(async symbol => {
      if (complete.has(symbol)) return;
      try {
        const row = await inspectPair(symbol,get,payload => verify(payload,browser));
        append({symbol,...row});
        if (["BOTH_FRESH","BOTH_PAST_OR_MIXED","OUTSIDE_BAR_HISTORY"].includes(row.state)) complete.add(symbol);
        else if (row.state !== "NO_RECORDED_CALL") failed = true;
      } catch (err) {
        failed = true;
        const code = String(err.message);
        append({symbol,state:"UNVERIFIED",code:/^[A-Z_0-9]{1,48}$/.test(code) ? code : "CHECK_FAILED"});
      }
    }));
    if (complete.size === 2) return;
    const now = Date.now();
    const next = failed && !retry ? now+9000 : first+(Math.floor((now-first)/interval)+1)*interval;
    if (next <= last+interval) arm(next,failed && !retry);
  }
  function arm(when, retry) {
    setTimeout(() => sample(retry).catch(() => {
      try { append({state:"FORWARD_ERROR"}); } catch { /* Preserve the primary monitor. */ }
    }),Math.max(0,when-Date.now())).unref();
  }
  arm(Math.max(first,Date.now()),false);
}

module.exports = {start,inspectPair};
