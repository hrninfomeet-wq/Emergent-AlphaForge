async page => {
  const origin="http://127.0.0.1:3302", api="http://127.0.0.1:8001/api";
  const errors=[],writes=[], snapshot=1798001840000, at=1798001820;
  const get = async path => {
    const res=await page.request.get(api+path,{maxRedirects:0,timeout:12000});
    if(res.status()!==200)throw Error(path+" "+res.status());
    return await res.json();
  };
  const signal=await get('/option-engine/lab/signals?symbol=SENSEX&session=2026-12-23&as_of_ms='+snapshot);
  const e=signal.events.find(x=>x.id==='s5-current-close-v2:SENSEX:2026-12-23:627:PE:signal');
  if(!e||e.instrument_key!=='BSE_FO|825285'||e.expiry!=='2026-12-24')throw Error('Unexpected contract');
  const histories={};
  for(const key of ['BSE_INDEX|SENSEX',e.instrument_key]){
    const data=await get('/charts/history/around?instrument_key='+encodeURIComponent(key)+'&timeframe=1m&at='+at);
    if(data.instrument?.instrument_key!==key||!data.bars.some(b=>b.time===at))throw Error("Missing candle");
    histories[key]={...data,bars:data.bars.filter(b=>b.time<=at).slice(-140),has_more:false};
  }
  const spot=histories['BSE_INDEX|SENSEX'].instrument, option=histories[e.instrument_key].instrument;
  page.setDefaultTimeout(5500);
  await page.clock.setFixedTime(snapshot);
  page.on('pageerror',err=>errors.push(String(err)));
  await page.routeWebSocket('**/*',s=>s.close());
  await page.route("**/*",async route=>{
    const req=route.request(), u=new URL(req.url()), path=u.pathname;
    if(req.method()==="GET" && u.origin===origin && (path.startsWith("/static/")||['/charts','/favicon.svg'].includes(path)))return route.continue();
    const headers={'Access-Control-Allow-Origin':'*'};
    if(req.resourceType()==='eventsource')return route.fulfill({status:204,headers});
    if(req.method()!=='GET')writes.push(path);
    let json={};
    if(path==='/api/option-engine/lab/signals' && u.searchParams.get('symbol')==='SENSEX')json=signal;
    if(path==='/api/charts/history')json=histories[u.searchParams.get('instrument_key')]||{};
    if(path==='/api/charts/options/expiries')json={underlying:spot,expiries:[e.expiry]};
    if(path==='/api/charts/options/chain')json={underlying:spot,expiry:e.expiry,spot:e.spot,status:'closed',rows:[{strike:e.strike,atm:true,pe:{instrument:option,ltp:e.premium}}]};
    if(path==='/api/strategies')json=[];
    return route.fulfill({headers,json});
  });
  await page.setViewportSize({width:1440,height:900});
  await page.goto(origin+'/charts',{waitUntil:'domcontentloaded'});
  const button=name=>page.getByRole('button',{name,exact:true});
  await button('SENSEX').click();
  await button('Choose option').click();
  await button('Load 82400 PE chart').click();
  await button('Why').waitFor();
  await page.waitForTimeout(500);
  const canvas=page.locator('.chart-canvas'), summary=await page.locator('.paired-astra').innerText();
  const r=await canvas.first().boundingBox();
  await page.mouse.move(r.x+340,r.y+180);
  await page.waitForTimeout(200);
  const timing=await page.locator('.chart-ohlc').allInnerTexts();
  await page.mouse.move(50,30);
  await page.waitForTimeout(200);
  await page.screenshot({path:'archive.png'});
  const state=async()=>page.evaluate(()=>({canvas:Array.from(document.querySelectorAll('.chart-canvas')).map(c=>c.offsetHeight),
    option:document.querySelector('[data-testid=chart-tile-1] h2').textContent,
    scroll:document.querySelector('[data-testid=page-content]').scrollHeight-document.querySelector('[data-testid=page-content]').clientHeight}));
  const before=await state();
  await button('Why').click();
  const detail=page.getByTestId('astra-inspection');
  await detail.waitFor({state:'visible'});
  const text=await detail.innerText();
  await page.waitForTimeout(400);
  const after=await state();
  const why=await detail.locator('code').first().textContent();
  await page.screenshot({path:'archive-inspected.png'});
  await page.keyboard.press("Escape");
  await detail.waitFor({state:'hidden'});
  const ids=[];
  for(const [x,y] of [[637,695],[1345,244]]){
    await page.waitForTimeout(350);
    await page.mouse.move(x,y);
    await page.mouse.click(x,y);
    await page.waitForTimeout(180);
    ids.push(await detail.isVisible()?await detail.locator("code").first().textContent():null);
    await page.keyboard.press('Escape');
    await page.mouse.move(52,32);
  }
  await button("Show data warnings").click();
  await button("Collapse data warnings").waitFor();
  await button("Collapse data warnings").click();
  const checks={ids,why,before,after,receipt:text.split("\n")[2],expected:e.id,clock:timing.map(v=>v.split("\n")[0]),errors,writes};
  return checks;
}
