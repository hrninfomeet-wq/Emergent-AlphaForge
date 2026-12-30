"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { inspectPair } = require("../tools/astra_forward_monitor.cjs");
const { verify } = require("../tools/astra_forward_charts.cjs");

const session="2026-12-28";
const end=Date.parse(session+"T09:40:00+05:30");

function fixture(symbol, delay=22000) {
  const now=() => end+delay;
  const nifty=symbol==="NIFTY";
  const [rule_id,label,side,strike,expiry,premium,instrument_key] = nifty
    ? ["failed","Range reversal","CE",25000,"2026-12-29",114.35,"NSE_FO|56655"]
    : ["retest","Range retest","PE",84300,"2026-12-31",245.10,"BSE_FO|824150"];
  const event={id:"forward-setups-v1:"+symbol+":"+session+":"+rule_id, rule_id, symbol,session,
    observation_only:true,interval_minutes:5, instrument_key, expiry,strike,side,
    contract_key:instrument_key+"|"+expiry,premium,entry:premium,spot:strike+3.50,
    stop:Math.ceil(premium*16)/20,target:Math.ceil(premium*28)/20,
    reason:nifty ? "Failed downside break. Price closed back inside the opening range." :
      "Opening range low retested and held on a bearish close. The option also rose over five minutes.",
    decision_ms:end+11000,evidence_cutoff_ms:end+10000,valid_until_ms:end+71000};
  const base={symbol,session,as_of_ms:now()};
  const snapshot={...base,status:"ENABLED",observation_only:true,events:[event],
    rules:[{id:rule_id,label,interval_minutes:5,symbols:[symbol]}]};
  function bars(val) {
    return Array.from({length:25},(_,i) => {
      const close=+(val+(i-24)*0.25).toFixed(2);
      return {time:end/1000-(25-i)*60,open:+(close-.25).toFixed(2),high:close+1,low:close-1,close};
    });
  }
  const option={...base,instrument_key,expiry,strike,side,timeframe:"1m",bars:bars(premium)};
  const index={...base,instrument_key:nifty?"NSE_INDEX|Nifty 50":"BSE_INDEX|SENSEX",
    timeframe:"1m",bars:bars(event.spot)};
  const read=async (route,q)=>{
    assert.equal(q.symbol,symbol);
    assert.equal(q.session,session);
    if(route==="experiments") return snapshot;
    assert.equal(route,"monitor-bars");
    return q.instrument_key===index.instrument_key?index:option;
  };
  return {read,now,option,index,snapshot,event};
}

test("no observation cannot produce a test marker",async()=>{
  const {read,now,snapshot}=fixture("NIFTY");
  snapshot.events=[];
  const result=await inspectPair("NIFTY",read,assert.fail,now);
  assert.equal(result.state,"NO_RECORDED_CALL");
});

test("reject cross-expiry data, missing bar, wrong signal ID and off-clock event",async()=>{
  for (const alter of [f=>f.option.expiry="2027-01-01",f=>f.index.bars.pop(),
    f=>f.event.id="other",f=>f.event.decision_ms=end+5000]) {
    const f=fixture("SENSEX"); alter(f);
    await assert.rejects(inspectPair("SENSEX",f.read,assert.fail,f.now),
      /WRONG_CONTRACT|MISSING_SIGNAL_BAR|INVALID_EVENT/);
  }
});

test("do not count an API response, one pane, or mismatched premium as a two-pane success",async()=>{
  const {read,now,event}=fixture("NIFTY");
  const index={label:"TEST BUY CE",time:end/1000-60,clicked:true,expired:false,price_match:true};
  const result={ok:true,index,event_id:event.id,symbol:event.symbol};
  const check=()=>inspectPair("NIFTY",read,async()=>result,now);
  assert.equal((await check()).state,"UNVERIFIED");
  result.option={...index,price_match:false};
  assert.equal((await check()).state,"PRICE_MISMATCH");
});

test("installed assets with simulated fresh and past calls, both real paired canvases",
  {skip:process.env.ASTRA_TEST_INSTALLED!=="1",timeout:45000},async()=>{
    const {chromium}=require(path.join(process.env.LOCALAPPDATA,"npm-cache","_npx",
      "31e32ef8478fbf80","node_modules","playwright"));
    const fs=require("node:fs");
    const executablePath=[chromium.executablePath(),path.join(process.env.ProgramFiles,"Google","Chrome","Application","chrome.exe"),
      path.join(process.env["ProgramFiles(x86)"],"Microsoft","Edge","Application","msedge.exe")].find(p=>fs.existsSync(p));
    const browser=await chromium.launch({headless:true,executablePath,args:["--disable-background-networking",
      "--disable-component-update","--disable-sync","--disable-default-apps",
      "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost"]});
    try {
      for(const delay of [22000,105000]) {
        await Promise.all(["NIFTY","SENSEX"].map(async symbol=>{
          const {read,now}=fixture(symbol,delay);
          // A fixture clock confined to this test. The session observer never sets a clock.
          const fakeTime={async newContext(opts){
            const ctx=await browser.newContext(opts);
            await ctx.clock.setFixedTime(now());
            return ctx;
          }};
          const result=await inspectPair(symbol,read,data=>verify(data,fakeTime),now);
          assert.equal(result.state,delay<71000?"BOTH_FRESH":"BOTH_PAST_OR_MIXED",JSON.stringify(result));
          assert.equal(result.checked.asset,"/static/js/main.5e34be69.js");
        }));
      }
      assert.equal(browser.contexts().length,0);
    } finally {await browser.close();}
  });
