"use strict";

// Read-only verification of one recorded TEST BUY on the installed paired
// workspace. No access to the operator's profile. The caller supplies the
// experiments snapshot, event_id, and index/option {instrument, bars}.
// CLI reads JSON stdin. --assets <offline build> disables all network access.
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const origin = "http://localhost:3000";
const ist = ms => new Date(ms + 19800000).toISOString();
const time = ms => ist(ms).slice(11, 19);
const price = value => value.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function validate(payload) {
  const { snapshot, event_id, index, option, timeframe = "1m" } = payload;
  const { symbol, session } = snapshot;
  const step = { "1m": 60, "5m": 300 }[timeframe];
  assert(step && snapshot.status === "ENABLED" && ["NIFTY", "SENSEX"].includes(symbol), "Unsupported chart scope");
  const matches = snapshot.events.filter(e => e.id === event_id);
  assert.equal(matches.length, 1, "Missing or duplicate event");
  const e = matches[0], rule = snapshot.rules.find(r => r.id === e.rule_id);
  assert(rule && e.session === session && e.symbol === symbol && e.decision_ms <= snapshot.as_of_ms &&
    ist(e.decision_ms).slice(0, 10) === session && e.valid_until_ms > e.decision_ms, "Wrong event scope");
  const key = symbol === "NIFTY" ? "NSE_INDEX|Nifty 50" : "BSE_INDEX|SENSEX";
  const contract = option.instrument;
  assert(index.instrument.kind === "index" && index.instrument.instrument_key === key &&
    contract.kind === "option" && contract.underlying_key === key && contract.instrument_key === e.instrument_key &&
    contract.expiry === e.expiry && contract.option_type === e.side && contract.strike === e.strike &&
    e.contract_key === e.instrument_key + "|" + e.expiry, "Mismatched underlying or option");
  const close = Math.floor(((e.evidence_cutoff_ms ?? e.decision_ms) - 10000) / 60000) * 60000;
  const candle = Math.floor((close - 1) / (step * 1000)) * step;
  for (const pane of [index, option]) {
    assert(pane.bars.every((b, i) => Number.isSafeInteger(b.time) && b.time % step === 0 &&
      (!i || b.time > pane.bars[i-1].time) && b.low > 0 && b.low <= Math.min(b.open, b.close) &&
      b.high >= Math.max(b.open, b.close)), "Malformed or unordered candles");
    assert(pane.bars.some(b => b.time === candle), "Signal candle missing from " + pane.instrument.kind);
  }
  return { symbol, timeframe, e, rule, close, candle };
}

// Read only the public canvas drawing operations. The dot locates the wick,
// the label supplies the hit target. A real hover must show the supplied OHLC.
function probe() {
  window.EventSource = class extends EventTarget { close() {} };
  const proto = CanvasRenderingContext2D.prototype;
  const { arc, fillText } = proto, dots = new WeakMap();
  window.testDraws = {};
  proto.arc = function (x, y, radius, ...rest) {
    if (radius === 3) dots.set(this, { x, y, color: this.fillStyle });
    return arc.call(this, x, y, radius, ...rest);
  };
  proto.fillText = function (text, x, y, ...rest) {
    const dot = dots.get(this), id = this.canvas.closest("[data-testid^=chart-tile-]")?.dataset.testid;
    if (id && dot && dot.color === this.fillStyle && /^TEST BUY (CE|PE)/.test(text)) {
      const rect = this.canvas.getBoundingClientRect();
      const toViewport = (a, b) => {
        const point = this.getTransform().transformPoint({ x:a, y:b });
        return { x:rect.left + point.x * rect.width / this.canvas.width,
          y:rect.top + point.y * rect.height / this.canvas.height };
      };
      window.testDraws[id + ":" + text.slice(9, 11)] = {
        text, at:Date.now(), anchor:toViewport(dot.x, dot.y),
        hit:toViewport(x + this.measureText(text).width / 2, y),
      };
    }
    return fillText.call(this, text, x, y, ...rest);
  };
}

async function inspect(page, pane, tile, scope) {
  const { e, candle, rule, close } = scope;
  const key = "chart-tile-" + tile + ":" + e.side;
  await page.waitForFunction(k => !!window.testDraws[k], key, { timeout: 3000 });
  const mark = await page.evaluate(k => window.testDraws[k], key);
  const expired = mark.text.endsWith(" · past");
  assert.equal(expired, mark.at >= e.valid_until_ms, "Wrong freshness on " + pane.instrument.kind);
  const host = page.getByTestId("chart-tile-" + tile);
  const bar = pane.bars.find(b => b.time === candle);
  const expected = ["open", "high", "low", "close"].map(k => price(bar[k]));
  await page.mouse.move(mark.anchor.x, mark.anchor.y);
  await page.waitForFunction(({ tile, hm, expected }) => {
    const header = document.querySelector('[data-testid="chart-tile-' + tile + '"] .chart-ohlc');
    return header?.textContent.includes(hm + " IST") &&
      expected.every((v, i) => header.querySelectorAll("b")[i]?.textContent === v);
  }, { tile, hm:time(candle * 1000).slice(0, 5), expected }, { timeout: 1800 });
  await page.mouse.move(mark.hit.x, mark.hit.y);
  await page.waitForTimeout(100);
  await page.mouse.click(mark.hit.x, mark.hit.y);
  const card = host.locator(".astra-test-card");
  await card.waitFor({ timeout: 2000 });
  if (await card.locator("select").count()) await card.locator("select").selectOption(e.id);
  const { text, status, at } = await card.evaluate(node => ({
    text:node.textContent, status:node.querySelector("header span").textContent, at:Date.now(),
  }));
  const pastAtClick = at >= e.valid_until_ms;
  assert.equal(status, (pastAtClick ? "Past" : "Observation only") + " · " + e.interval_minutes + "m",
    "Freshness changed or incorrect at click");
  const contract = [e.symbol, e.strike, e.side, "·", e.expiry].join(" ");
  assert(text.includes(contract) && text.includes(rule.label) && text.includes(e.reason) &&
    text.includes("Close " + time(close)) && text.includes("Seen " + time(e.decision_ms)) &&
    text.includes("Spot " + price(e.spot)) && text.includes("Premium ₹" + price(e.premium)) &&
    text.includes("Recovered warm-up") === !!e.recovered_warmup, "Incorrect test call details");
  const levels = [e.entry, e.stop, e.target];
  assert.deepEqual(await card.locator("dd").allTextContents(), levels.map(n => n == null ? "—" : "₹" + price(n)));
  await page.keyboard.press("Escape");
  await card.waitFor({ state:"hidden" });
  const value = tile ? e.premium : e.spot;
  return { time:candle, label:mark.text, expired:expired || pastAtClick, draw_ms:mark.at, click_ms:at,
    transitioned:expired !== pastAtClick, price:value, candle_close:bar.close,
    price_match:value === bar.close, levels, clicked:true };
}

async function run(payload, browser, assets) {
  const { snapshot, event_id, index, option } = payload || {};
  const result = { ok:false, event_id, as_of_ms:snapshot?.as_of_ms };
  let ctx;
  try {
    const scope = validate(payload);
    const { symbol, timeframe } = scope;
    Object.assign(result, { symbol, timeframe });
    if (!assets) assert.equal(ist(Date.now()).slice(0, 10), snapshot.session, "Not today's snapshot");
    ctx = await browser.newContext({ serviceWorkers:"block", viewport:{ width:1680, height:900 }, deviceScaleFactor:1 });
    ctx.setDefaultTimeout(3500);
    await ctx.routeWebSocket("**/*", ws => ws.close());
    const errors = [];
    const intercept = async route => {
      const req = route.request(), url = new URL(req.url()), name = url.pathname;
      if (req.method() === "GET" && url.origin === origin &&
          (name === "/charts" || /^\/static\/(js|css|media)\/[A-Za-z0-9._-]+$/.test(name))) {
        if (/^\/static\/js\/main\..*\.js$/.test(name)) result.asset = name;
        if (assets) return route.fulfill({ path:path.join(assets, name === "/charts" ? "index.html" : name) });
        const res = await fetch(origin + name, { redirect:"error", signal:AbortSignal.timeout(5000) });
        return route.fulfill({ status:res.status, contentType:res.headers.get("content-type"), body:Buffer.from(await res.arrayBuffer()) });
      }
      if (!name.startsWith("/api/")) return route.abort();
      const headers = { "Access-Control-Allow-Origin":"*", "Access-Control-Allow-Headers":"*" };
      if (req.method() === "OPTIONS") return route.fulfill({ status:204, headers });
      if (req.method() !== "GET") return route.fulfill({ status:403, headers, json:{} });
      const key = url.searchParams.get("instrument_key");
      const pane = [index, option].find(p => p.instrument.instrument_key === key);
      let json = {};
      if (name === "/api/charts/instruments") json = { items:[option.instrument] };
      else if (name === "/api/charts/history" && pane && url.searchParams.get("timeframe") === timeframe)
        json = { ...pane, timeframe, source:"monitor", has_more:false, volume_available:pane === option };
      else if (name === "/api/option-engine/lab/experiments" && url.searchParams.get("symbol") === symbol &&
          url.searchParams.get("session") === snapshot.session) json = snapshot;
      else if (name === "/api/charts/analysis/catalog" && pane)
        json = { instrument:pane.instrument, timeframe, overlays:[], strategies:[] };
      else if (name === "/api/strategies") json = [];
      else if (name === "/api/charts/watchlist") json = { items:[] };
      else return route.fulfill({ status:503, headers, json:{} });
      return route.fulfill({ headers, json });
    };
    await ctx.route("**/*", route => intercept(route).catch(async err => {
      errors.push(err.message);
      await route.abort().catch(() => {});
    }));
    const page = await ctx.newPage();
    if (assets) await page.clock.setFixedTime(snapshot.as_of_ms);
    page.on("pageerror", err => errors.push(err.message));
    await page.addInitScript(probe);
    await page.goto(origin + "/charts", { waitUntil:"domcontentloaded", timeout:8500 });
    if (symbol === "SENSEX") await page.getByRole("button",{name:"SENSEX",exact:true}).click();
    if (timeframe === "5m") await page.getByRole("button",{name:"5m",exact:true}).click();
    await page.getByRole("button",{name:"Choose option",exact:true}).waitFor();
    await page.keyboard.type(String(option.instrument.strike), { delay:30 });
    await page.locator(".chart-key-search").getByRole("option").first().click();
    await page.getByTestId("chart-tile-1").locator(".chart-canvas").waitFor();
    await page.waitForTimeout(500);
    result.index = await inspect(page, index, 0, scope);
    result.option = await inspect(page, option, 1, scope);
    assert(!errors.length && result.asset, "Chart bundle error: " + (errors[0] || "main script unavailable"));
    result.ok = true;
  } catch (e) { result.error = String(e.message).slice(0, 240); }
  finally { if (ctx) await ctx.close().catch(() => {}); }
  return { ...result, checked_ms:Date.now() };
}

const verify = (payload, browser) => run(payload, browser);
module.exports = { verify };

if (require.main === module) {
  for (const stream of [process.stdout, process.stderr]) {
    stream.on("error", () => { process.exitCode = 1; });
  }
  (async () => {
    assert(process.argv.length === 2 || (process.argv.length === 4 && process.argv[2] === "--assets"),
      "Expected stdin and optional --assets <offline build>");
    const payload = JSON.parse(fs.readFileSync(0,"utf8").replace(/^\uFEFF/, ""));
    const assets = process.argv[2] === "--assets" ? path.resolve(process.argv[3]) : null;
    let chromium;
    try { ({chromium} = require("playwright")); }
    catch { ({chromium} = require(path.join(process.env.LOCALAPPDATA, "npm-cache", "_npx",
      "31e32ef8478fbf80", "node_modules", "playwright"))); }
    const browser = await chromium.launch({headless:true, channel:"chrome", args:["--disable-background-networking"]});
    try {
      const result = await run(payload, browser, assets);
      if (!result.ok) process.exitCode = 1;
      process.stdout.write(JSON.stringify(result) + "\n");
    } finally { await browser.close(); }
  })().catch(err => { process.exitCode = 1; process.stderr.write(String(err.message) + "\n"); });
}
