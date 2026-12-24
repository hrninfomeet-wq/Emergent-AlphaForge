async page => {
  const origin = 'http://127.0.0.1:3302';
  const errors = [], writes = [], checks = {};
  const fail = (condition, message) => { if(!condition) throw Error(message); };
  const get = (name, root=page) => root.getByRole("button",{name, exact:true});
  const snap = async name => await page.screenshot({path:name+'.png', fullPage:true});
  page.setDefaultTimeout(4500);
  page.on("pageerror", error => errors.push(String(error)));
  await page.routeWebSocket("**/*", ws => ws.close());
  const n = {instrument_key:'NSE_INDEX|Nifty 50',kind:'index',symbol:'NIFTY',name:'Nifty 50',segment:'NSE_INDEX',exchange:'NSE'};
  const s = {instrument_key:'BSE_INDEX|SENSEX',kind:'index',symbol:'SENSEX',name:'SENSEX',segment:'BSE_INDEX',exchange:'BSE'};
  const legs = [n,s].flatMap((u, i)=>['CE','PE'].map((option_type,j) => ({
    symbol:u.symbol+' '+(i?82400:25000)+' '+option_type, kind:'option', instrument_key:u.exchange+'_FO|'+(825282+2*i+j),
    underlying_key:u.instrument_key, underlying:u.symbol, segment:u.exchange+'_FO', exchange:u.exchange,
    name:u.symbol, strike:i?82400:25000, option_type, expiry:"2030-12-26", lot_size:20
  })));
  let mismatch = false;
  const all = [n,s,...legs];
  const key = 'alphaforge.chart.pair.v1';
  await page.route("**/*", async route => {
    const req = route.request(), u = new URL(req.url()), p = u.pathname, instrument_key=u.searchParams.get('instrument_key');
    if(req.method() === 'GET' && u.origin===origin && (p.startsWith('/static/')||['/charts','/favicon.svg'].includes(p))) return route.continue();
    const headers = {'Access-Control-Allow-Origin':'*','Access-Control-Allow-Headers':'*','Access-Control-Allow-Methods':'GET,POST,OPTIONS'};
    if(req.method()==='OPTIONS'||req.resourceType()==='eventsource')return route.fulfill({status:204,headers});
    const instrument=all.find(i=>i.instrument_key===instrument_key);
    const option=instrument?.kind==='option';
    let json={};
    if(req.method()!=='GET'){
      writes.push(p);
      if(p==='/api/conditional-orders/chart/preview'){
        const body = req.postDataJSON(), leg=legs.find(i=>i.instrument_key===body.instrument_key);
        json={preview_id:'fixture',summary:{...body, instrument:leg.underlying,option_type:leg.option_type,expiry:leg.expiry,
          strike_rule:{kind:'DIRECT',price:leg.strike}, side:'BUY',symbol:leg.symbol,quantity:20,warning:'Fixture only'}};
      }
    } else if (p==='/api/charts/history' && instrument){
      const timeframe=u.searchParams.get('timeframe'), step=timeframe==='5m'?300:60;
      const start=1797997500, offset=option?125:instrument===s?82400:25000;
      const value=i=>offset+(Math.sin(i/13)+.03*i+Math.cos(i*.47)*.24+Math.sin(i*.93)*.1)* (option?7:25);
      const bars=Array.from({length:100},(_,i)=>({time:start+step*i, open:value(i),close:value(i+1),
        high:Math.max(value(i),value(i+1))+(option?1:5), low:Math.min(value(i),value(i+1))-(option?1:4),volume:option?200:0}));
      json={timeframe, instrument:mismatch&&option?{...instrument,expiry:'2030-12-27'}:instrument,bars,has_more:false,volume_available:option,source:'fixture'};
    } else if(p==='/api/charts/options/expiries')json={underlying:instrument,expiries:[legs[0].expiry]};
    else if(p==='/api/charts/options/chain'){
      const [ce,pe]=legs.filter(l=>l.underlying_key===instrument_key);
      json={underlying:instrument,expiry:ce.expiry,spot:ce.strike,status:'closed',rows:[{strike:ce.strike,atm:true,ce:{instrument:ce,ltp:125},pe:{instrument:pe,ltp:119}}]};
    } else if (p==='/api/conditional-orders/chart/metadata')json={supported:true,contract:{...instrument,tick_size:0.05},live_available:false,
      paper_order_types:['MARKET','LIMIT','STOP_LIMIT'],live_order_types:['LIMIT','STOP_LIMIT'],max_lots:5};
    else if (p==='/api/conditional-orders/chart/orders')json={rows:[],as_of_ms:Date.now()};
    else if (p==='/api/charts/positions')json={positions:[],as_of_ms:Date.now()};
    else if (p==='/api/charts/instruments')json={items:legs.filter(l=>l.strike===82400)};
    else if (p==='/api/strategies')json=[];
    return route.fulfill({headers,json});
  });
  await page.setViewportSize({width:1440,height:900});
  await page.goto(origin+"/charts",{waitUntil:'domcontentloaded'});
  await get("Choose option").waitFor();
  await page.waitForTimeout(350);
  const trade=page.locator('.pair-trade');
  const check = async (id,fn) => {checks[id]=await fn();fail(checks[id],id);};
  const read = async () => page.evaluate(k=>JSON.parse(localStorage.getItem(k)),key);
  await check("empty",async()=>await trade.isDisabled()&&await page.locator('.chart-canvas').count()===1);
  await snap('empty');
  await get("Choose option").click();
  await get("Load 25000 CE chart").click();
  await page.waitForSelector('.pair-trade:enabled');
  await page.waitForTimeout(500);
  const measure=async(w,h)=>{
    await page.setViewportSize({width:w,height:h});
    await page.waitForTimeout(300);
    const info=await page.evaluate(()=>({body:document.documentElement.scrollWidth,
      canvas:[...document.querySelectorAll('.chart-canvas')].map(c=>{const r=c.getBoundingClientRect();return [r.x,r.y,r.width,r.height].map(Math.round)}),
      scroll:document.querySelector('[data-testid=page-content]').scrollWidth-document.querySelector('[data-testid=page-content]').clientWidth}));
    await snap('pair-'+w);
    return info;
  };
  checks.wide=await measure(1440,900);
  checks.laptop=await measure(1366,768);
  checks.narrow=await measure(390,844);
  await page.setViewportSize({width:1440,height:900});
  fail(checks.laptop.canvas.every(row=>row[3]>=768*.7 && row[1]+row[3]<768) && checks.wide.canvas.every(row=>row[3]>=900*.7 && row[1]+row[3]<900),"plot height");
  fail(!checks.narrow.scroll && checks.narrow.canvas[0][1]<checks.narrow.canvas[1][1],"narrow layout");
  await get('5m').click();
  await page.waitForSelector('.pair-trade:enabled');
  await check("interval",async()=>(await read()).pairs.NIFTY.every(t=>t.timeframe==='5m'));
  await get('1m').click();
  await page.waitForSelector('.pair-trade:enabled');
  await get("SENSEX").click();
  await get("Choose option").click();
  await get("Load 82400 PE chart").click();
  await page.waitForSelector('.pair-trade:enabled');
  await get("Nifty 50").click();
  await page.waitForSelector('.pair-trade:enabled');
  await page.reload({waitUntil:'domcontentloaded'});
  await page.waitForSelector('.pair-trade:enabled');
  await check("pins",async()=>{const a=await read();return a.symbol==='NIFTY'&&a.pairs.NIFTY[1].instrument.option_type==='CE'&&a.pairs.SENSEX[1].instrument.option_type==='PE'});

  const left=page.locator('[data-testid=chart-tile-0]'), right=page.locator('[data-testid=chart-tile-1]');
  await get('Watchlist').click();
  const search=page.getByRole("combobox",{name:"Search for index or option"});
  await search.fill("82400");
  await page.locator('.pair-symbol-panel .chart-search-menu button').first().waitFor();
  await search.press("Enter");
  await page.getByText(/Select SENSEX first/).waitFor();
  await check("wrongIndexSearch",async()=>(await read()).symbol==="NIFTY");
  await get("Close panel").click();
  await right.locator('h2').click();
  await get('Signals').click();
  const live=page.getByRole('switch',{name:'ASTRA Live',exact:true});
  const replay=page.getByRole('switch',{name:'ASTRA Replay',exact:true});
  await check("optionControls",async()=>await page.getByRole('switch',{name:'Premium signals',exact:true}).isVisible());
  await check("astraDefaults",async()=>await live.isChecked() && !await replay.isChecked());
  await live.click();
  await left.locator('h2').click();
  await check("sharedLiveSwitch",async()=>!await live.isChecked());
  await live.click();
  await replay.click();
  await check("replayOn",async()=>await replay.isChecked());
  await replay.click();
  await get('Research').click();
  await snap('research');
  await get('Close panel').click();
  await get('Indicators 1').click();
  await page.getByLabel('Indicator settings',{exact:true}).waitFor();
  await get('Close panel').click();
  await trade.click();
  await page.getByLabel('Chart trading').waitFor();
  await page.getByRole('spinbutton',{name:'Limit price'}).fill('100');
  await page.getByRole('spinbutton',{name:'Stop loss'}).fill('80');
  await get('Review BUY').click();
  await get('Confirm PAPER').waitFor();
  await check("review",async()=>(await page.getByRole('dialog').innerText()).includes("NIFTY 25000 CE") && await get('SENSEX').isDisabled());
  await get('Back').click();
  await snap('trading');
  await get('Close panel').click();
  await get('Bar replay').click();
  await get('Exit replay').waitFor();
  await check("isolated",async()=>await trade.isDisabled() && await right.isHidden() && (await page.locator('.paired-astra').innerText()).includes('Historical'));
  await get('Exit replay').click();
  await page.waitForSelector('.pair-trade:enabled');
  await right.locator('h2').click();
  await get("Full screen chart 2").click();
  await check("focus",async()=>await left.isHidden() && await right.isVisible());
  await page.keyboard.press("Escape");
  await left.waitFor();
  await get('Classic layout').click();
  await get('Index + option').waitFor();
  const classic = await page.evaluate(()=>localStorage.getItem('alphaforge.chart.layout.v1'));
  await get("Index + option").click();
  await page.waitForSelector('.pair-trade:enabled');
  await check("classicSaved",async()=>classic===await page.evaluate(()=>localStorage.getItem('alphaforge.chart.layout.v1')));
  mismatch = true;
  await get('SENSEX').click();
  await page.getByText(/Chart response did not match/).first().waitFor();
  await check("wrongExpiry",async()=>await trade.isDisabled());
  await page.evaluate(k=>{const state=JSON.parse(localStorage.getItem(k));state.pairs.SENSEX[1].instrument.expiry="2020-01-01";localStorage.setItem(k,JSON.stringify(state))},key);
  await page.reload({waitUntil:'domcontentloaded'});
  await page.getByText('Pinned option expired').waitFor();
  await check("expired",async()=>await trade.isDisabled() && await page.locator('.chart-canvas').count()===1);
  fail(!errors.length, JSON.stringify(errors));
  fail(writes.length===1 && writes[0].endsWith('/chart/preview'),JSON.stringify(writes));
  return {checks,errors,writes};
}
