// Passive local monitor. Start with astra_latency_monitor.ps1, never a user profile.
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const net = require("node:net");
const { setTimeout: sleep } = require("node:timers/promises");

const [mode, session, duration] = process.argv.slice(2);
const local = process.env.LOCALAPPDATA;
const pipe = "\\\\.\\pipe\\AlphaForge-AstraLatency-" + session;
const output = path.join(local, "AlphaForge", "astra-checkpoints", session, "monitor.ndjson");
// Use the exact UI origin admitted by the installed API's CORS policy.
const origin = "http://localhost:3000";
const url = origin + "/astra-latency-monitor";
const api = "/api/option-engine/lab/";
const hosts = new Set([origin, "http://localhost:8001", "http://127.0.0.1:8001"]);
const ist = () => new Date(Date.now() + 330 * 60000).toISOString().slice(0, 10);
const close = Date.parse(session + "T15:31:00+05:30");
const live = () => session === ist() && Date.now() < close;
const smoke = mode === "smoke";
const write = (row) => process.stdout.write(JSON.stringify(row) + "\n");

// A checkpoint requests a fresh read from the hidden owner, including on quiet days.
// A hung pipe cannot be mistaken for a missing one.
async function request() {
  return new Promise((resolve, reject) => {
    const client = net.createConnection(pipe);
    let line = "";
    client.setTimeout(12000, () => client.destroy(new Error("timeout")));
    client.on("data", data => {
      line += data;
      if (line.length > 16384) client.destroy(new Error("overflow"));
    });
    client.on("error", err => err.code === "ENOENT" ? resolve(null) : reject(err));
    client.on("end", () => {
      try { resolve(JSON.parse(line)); } catch (err) { reject(err); }
    });
  });
}

async function check() {
  const deadline = Date.now() + 30000;
  do {
    const answer = await request();
    if (answer && answer.state !== "starting") {
      write(answer);
      return answer.state === "running" ? 0 : 1;
    }
    if (!answer && mode === "check") return 3;
    await sleep(500);
  } while (Date.now() < deadline);
  write({state:"startup-timeout", session});
  return 1;
}

function allowed(req) {
  const u = new URL(req.url());
  const method = req.method(), name = u.pathname;
  if (!hosts.has(u.origin) || u.username || u.password) return false;
  if (name === "/astra-latency-monitor")
    return req.isNavigationRequest() && method === "GET" && req.url() === url;
  if (req.isNavigationRequest()) return false;
  if (method === "GET" && u.origin === origin &&
      (name.startsWith("/static/") || name === "/favicon.svg")) return true;
  return method === "GET" && ["/api/build-info", api+"signals", api+"tick-stream", api+"monitor-bars"].includes(name)
      || method === "POST" && name === api+"latency";
}

async function build(context) {
  for (const host of ["http://127.0.0.1:8001", "http://localhost:8001", origin]) {
    try {
      const res = await context.request.get(host + "/api/build-info", {timeout: 2500, maxRedirects: 0});
      try {
        if (!res.ok()) continue;
        const meta = await res.json();
        if (/^[0-9a-f]{40,64}$/.test(meta.git_revision) && /^[0-9a-f]{64}$/.test(meta.source_sha256))
          return meta;
      } finally { await res.dispose(); }
    } catch { /* No fallback outside the local API origins. */ }
  }
  return null;
}

// Extract only health fields. No option tape, quote prices, page text or account data.
function inspect(root) {
  const now = Date.now();
  const number = field => field && Number.isSafeInteger(+field) ? +field : null;
  const pairs = Array.from(root.querySelectorAll("[data-pair]"), pair => {
    const feedMs = number(pair.dataset.feedMs);
    const panes = Array.from(pair.querySelectorAll("[data-pane][data-symbol]"), node => {
      const d = node.dataset;
      const asOf = number(d.asOfMs), last = number(d.latestTime);
      const selected = number(d.selectedMs), first = number(d.firstBarMs), current = number(d.firstLiveMs);
      return {symbol:d.symbol, pane:d.pane, status:d.status, bars:number(d.bars),
        events:number(d.events), contract:d.contract || null, selected_ms:selected,
        first_bar_ms:first, first_live_ms:current, warmup_ms:first && selected ? first-selected : null,
        as_of_ms:asOf, response_age_ms:asOf ? now-asOf : null,
        last_bar_ms:last ? last*1000 : null, bar_age_ms:last ? now-last*1000 : null};
    });
    return {symbol:pair.dataset.pair, session:pair.dataset.session, feed:pair.dataset.feed,
      feed_ms:feedMs, feed_age_ms:feedMs ? now-feedMs : null, panes};
  });
  return {session:root.dataset.session, visible:root.dataset.visible === "true" && !document.hidden, pairs};
}

async function monitor() {
  let server, browser, page, context, timer, interval, sample, bundle;
  let initialized = false, done = false, navigated = false, stage = "lock", revision = null;
  const counters = {writes:0, write_failures:0, read_failures:0, blocked:0, page_errors:0};
  function emit(state, details = {}) {
    const record = {state, at_ms:Date.now(), pid:process.pid, revision, ...counters, ...details};
    if (smoke) write(record);
    else fs.appendFileSync(output, JSON.stringify(record) + "\n", {encoding:"utf8"});
    return record;
  }
  async function finish(state, code) {
    if (done) return;
    done = true;
    clearTimeout(timer);
    clearInterval(interval);
    server?.close();
    const hardStop = setTimeout(() => process.exit(1), 5000);
    try { emit(state, {stage}); } catch { code = 1; }
    try { await browser?.close(); } finally { clearTimeout(hardStop); process.exit(code); }
  }
  async function snapshot() {
    if (done) return {state:"closed"};
    if (!smoke && !live()) return finish("closed",0);
    const [data, meta] = await Promise.all([
      page.locator("[data-testid=astra-latency-monitor]").evaluate(inspect, null, {timeout:4000}),
      build(context),
    ]);
    if (done) return {state:"closed"};
    revision = meta?.git_revision || null;
    const faults = [];
    if (!meta || !bundle || !bundle.includes(revision) || !bundle.includes(meta.source_sha256))
      faults.push("build");
    if (!data.visible || data.session !== ist() || page.url() !== url) faults.push("scope");
    const now = Date.now();
    const expectBars = !smoke && now >= Date.parse(session+"T09:17:00+05:30") && now < close-60000;
    for (const symbol of ["NIFTY", "SENSEX"]) {
      const pair = data.pairs.find(row => row.symbol === symbol);
      if (!pair || pair.session !== data.session || !["index","option"].every(pane =>
          pair.panes.some(p => p.pane === pane && p.symbol === symbol))) {
        faults.push(symbol+"-layout");
        continue;
      }
      if (pair.feed !== "connected" || pair.feed_age_ms === null || pair.feed_age_ms > 30000)
        faults.push(symbol+"-feed");
      if (pair.panes.some(p => p.status === "unavailable" || p.response_age_ms > 15000))
        faults.push(symbol+"-bars");
      if (expectBars && pair.panes.some(p => (p.pane === "index" ||
          p.selected_ms && now-p.selected_ms > 15000) && (!p.last_bar_ms || p.bar_age_ms > 120000)))
        faults.push(symbol+"-stale");
    }
    if (counters.page_errors || counters.write_failures) faults.push("client");
    return emit(faults.length ? "degraded" : "running", {...data, faults});
  }
  function checkpoint() {
    if (!initialized) return Promise.resolve({state:"starting"});
    if (!sample) sample = snapshot().catch(() => {
      if (done) return {state:"closed"};
      return emit("failed", {stage:"checkpoint"});
    }).finally(() => { sample = null; });
    return sample;
  }
  try {
    if (!smoke) {
      server = net.createServer(socket => {
        socket.on("error", () => {});
        checkpoint().then(row => socket.end(JSON.stringify(row))).catch(() => finish("failed",1));
      });
      await new Promise((resolve, reject) => {
        server.once("error",reject);
        server.listen(pipe,resolve);
      });
      timer = setTimeout(() => finish("closed",0), Math.max(1,close-Date.now()));
      interval = setInterval(() => checkpoint().catch(() => finish("failed",1)), 60000);
    }
    stage = "launch";
    const {chromium} = require(path.join(local,"npm-cache","_npx","31e32ef8478fbf80","node_modules","playwright"));
    const exe = [chromium.executablePath(),
      path.join(process.env.ProgramFiles,"Google","Chrome","Application","chrome.exe"),
      path.join(process.env["ProgramFiles(x86)"],"Microsoft","Edge","Application","msedge.exe")
    ].find(p => fs.existsSync(p));
    if (!exe) throw new Error("No installed local Chromium");
    browser = await chromium.launch({headless:true, executablePath:exe, timeout:12000,
      args:["--disable-background-networking","--disable-component-update","--disable-sync",
            "--disable-default-apps","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost"]});
    browser.on("disconnected", () => finish("browser-exit",1));
    context = await browser.newContext({viewport:{width:1540,height:960}, serviceWorkers:"block"});
    await context.route("**/*", async route => {
      const req = route.request();
      if (!allowed(req) || req.isNavigationRequest() && navigated) {
        if (!req.url().startsWith("https://fonts.")) counters.blocked++;
        return route.abort("blockedbyclient");
      }
      if (req.isNavigationRequest()) navigated = true;
      return route.continue();
    });
    await context.routeWebSocket("**/*", ws => ws.close());
    page = await context.newPage();
    context.on("page", popup => popup.close().catch(() => {}));
    page.on("pageerror", () => counters.page_errors++);
    page.on("crash", () => finish("page-crash",1));
    page.on("close", () => finish("page-closed",1));
    page.on("response", async res => {
      const p = new URL(res.url()).pathname;
      if (/^\/static\/js\/main\.[a-z0-9]+\.js$/.test(p)) {
        try { bundle = await res.body(); } catch { counters.read_failures++; }
      }
      if (p === api+"latency") {
        if (res.status() === 204) counters.writes++;
        else counters.write_failures++;
      } else if (p.startsWith(api) && res.status() >= 400) counters.read_failures++;
    });
    page.on("requestfailed", req => {
      const p = new URL(req.url()).pathname;
      if (p === api+"latency") counters.write_failures++;
      else if (p.startsWith(api) && req.failure()?.errorText !== "net::ERR_ABORTED") counters.read_failures++;
    });
    stage = "navigate";
    await page.goto(url,{waitUntil:"domcontentloaded",timeout:10000});
    stage = "layout";
    await page.waitForSelector("[data-testid=astra-latency-monitor]",{timeout:8000});
    if (smoke) await sleep(Number(duration)*1000);
    else await sleep(2500);
    stage = "active";
    initialized = true;
    const first = await checkpoint();
    if (smoke) return finish("closed",first.state === "running" ? 0 : 1);
    try {
      require("./astra_forward_monitor.cjs").start(browser, session, path.dirname(output), revision);
    } catch {
      emit("forward-check-unavailable");
    }
  } catch (err) {
    if (stage === "lock" && err.code === "EADDRINUSE") return;
    return finish("failed",1);
  }
}

async function main() {
  if (session !== "2026-12-28" || !["check","wait","run","smoke"].includes(mode)) return 2;
  if (smoke ? live() || !/^\d+$/.test(duration) || +duration < 5 || +duration > 45 : !live()) {
    write({state:"outside-session",session});
    return 2;
  }
  if (mode === "check" || mode === "wait") return check();
  await monitor();
}

main().then(code => { if (code !== undefined) process.exitCode = code; })
  .catch(() => { write({state:"unresponsive",session}); process.exitCode = 1; });
