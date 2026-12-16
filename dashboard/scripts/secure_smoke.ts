// Runs against the built dashboard and a real simulator, with secrets kept in this test process.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { chromium, type Page } from "playwright";

const web = process.env.WEB_URL ?? "http://127.0.0.1:3100";
const dashboard = path.resolve(import.meta.dirname, "..");
const env = (p: string, k: string) => fs.readFileSync(p, "utf8").split(/\r?\n/)
  .find((line) => line.startsWith(k + "="))?.slice(k.length + 1).trim();
const login = process.env.DASHBOARD_PASSWORD || env(path.join(dashboard, ".env.local"), "DASHBOARD_PASSWORD");
const secrets = [env(path.join(dashboard, "..", ".env"), "MQTT_DASHBOARD_PASS"),
  process.env.MQTT_DASHBOARD_PASS].filter((v): v is string => !!v);
assert.ok(login && secrets.length);
function privateCheck(value: string | Buffer) {
  const bytes = Buffer.from(value);
  assert.ok(!secrets.some((secret) => bytes.includes(secret)), "broker credential exposure");
}
interface Telemetry { kind: string; name?: string; msg?: Record<string, unknown>; retained?: boolean; id?: string; src?: string; grant?: string }
declare global { interface Window { flybotProbe: Telemetry[]; flybotStopRequests?: boolean } }
const checks: string[] = [];
const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1200, height: 1000 } });
const responseChecks: Promise<void>[] = [];
let sockets = 0;
const motion: { at: number; order: number; status: number; src: string; seq: number }[] = [];
const motionResponses: Promise<void>[] = [];
let driveSender: string | undefined;
let lossAt = 0;
try {
  await context.addInitScript(() => {
    const Native = window.EventSource;
    window.flybotProbe = [];
    window.EventSource = class extends Native {
      constructor(url: string | URL, opts?: EventSourceInit) {
        super(url, opts);
        this.addEventListener("message", ({ data }) => {
          window.flybotProbe.push(JSON.parse(data));
          if (window.flybotProbe.length > 1200) window.flybotProbe.shift();
        });
      }
    };
  });
  context.on("response", (r) => {
    privateCheck(r.url());
    if (r.request().resourceType() !== "eventsource") {
      responseChecks.push(r.body().then(privateCheck, () => { /* redirects and deliberately aborted requests */ }));
    }
  });
  const open = async () => {
    const page = await context.newPage();
    page.on("websocket", () => sockets++);
    await page.goto(web);
    return page;
  };
  const one = await open();
  await one.waitForURL(web + "/login");
  assert.equal((await context.request.get(web + "/api/live")).status(), 401);
  assert.equal((await context.request.post(web + "/api/commands", { data: {} })).status(), 401);
  await one.getByLabel("Password").fill(login);
  await one.getByRole("button", { name: "Sign in" }).click();
  await one.waitForURL(web + "/");
  await one.waitForFunction(() => window.flybotProbe.some((e) => e.kind === "grant" && e.grant));
  assert.equal((await context.request.get(web + "/api/mqtt-config")).status(), 404);
  const head = await context.request.head(web + "/api/live");
  assert.equal(head.status(), 204);
  assert.equal(head.headers()["cache-control"], "no-store");
  const tab = (p: Page) => p.evaluate(() => window.flybotProbe.find((e) => e.kind === "tab")!);
  const grant = (p: Page) => p.evaluate(() => window.flybotProbe.filter((e) => e.kind === "grant").at(-1)?.grant ?? "");
  const status = (p: Page, value: string) => p.waitForFunction((v) =>
    window.flybotProbe.filter((e) => e.name === "status").at(-1)?.msg?.st === v, value);
  const first = await tab(one);
  const payload = (topic: string, fields: object, order: number, g: string, id = first.id) =>
    ({ tab: id, order, grant: g, topic, fields });
  const ordering: { src: string; seq: number }[] = [];
  const send = async (data: object | string, origin = web) => {
    const response = await context.request.post(web + "/api/commands", {
      data, headers: { origin, "content-type": "application/json" },
    });
    if (response.status() === 202 && typeof data === "object" && "topic" in data && data.topic === "cmd/manual") {
      const headers = response.headers();
      assert.equal(headers["x-flybot-src"], first.src);
      ordering.push({ src: headers["x-flybot-src"], seq: Number(headers["x-flybot-seq"]) });
    }
    return response.status();
  };
  const wrong = payload("cmd/manual", { l: .2, r: .2 }, 1, await grant(one));
  assert.equal(await send(wrong, "https://invalid.example"), 403);
  assert.equal(await send({ ...wrong, topic: "sensors" }), 400);
  assert.equal(await send({ ...wrong, fields: { l: 1, r: 1, ttl: 1 } }), 400);
  assert.equal(await send({ ...wrong, fields: { l: 2, r: 1 } }), 400);
  assert.equal(await send(JSON.stringify(wrong).replace("0.2", "1e400")), 400);
  assert.equal(await send(" ".repeat(3000)), 400);
  assert.equal(await send({ ...wrong, tab: "0".repeat(32) }), 409);
  assert.equal(await send(payload("cmd/mode", { m: "manual" }, 1, await grant(one))), 202);
  await status(one, "manual");
  assert.equal(await send(payload("brain/control", { c: "param", k: "states.hunger_start", val: 0 }, 2, "")), 202);
  await one.waitForFunction((src) => window.flybotProbe.some((e) => {
    const ack = e.msg?.ack as { src?: string; ok?: boolean } | undefined;
    return e.name === "brain/state" && ack?.src === src && ack?.ok;
  }), first.src);
  checks.push("authentication, removed credential route, origin/size/fields/metadata validation");

  const two = await context.newPage();
  two.on("websocket", () => sockets++);
  let connections = 0;
  await two.route("**/api/live", (route) => {
    if (route.request().method() === "GET" && ++connections === 1) return route.abort();
    return route.continue();
  });
  await two.goto(web);
  await two.waitForFunction(() => window.flybotProbe.some((e) => e.name === "cmd/mode" && e.retained && e.msg?.m === "manual"));
  assert.ok(connections >= 2);
  const other = await tab(two);
  assert.notEqual(first.src, other.src);
  driveSender = other.src;
  checks.push("SSE reconnect, retained manual mode, distinct tab senders");
  await two.evaluate(() => {
    const fetchNormally = window.fetch.bind(window);
    window.fetch = (resource, options) => {
      const body = resource === "/api/commands" && typeof options?.body === "string" ? JSON.parse(options.body) : null;
      if (body?.topic === "cmd/manual" && (window.flybotStopRequests || (body.fields.l === 0 && body.fields.r === 0)))
        return Promise.resolve(new Response(null, { status: 204 }));
      return fetchNormally(resource, options);
    };
  });

  two.on("request", (req) => {
    if (!req.url().endsWith("/api/commands")) return;
    const body = req.postDataJSON();
    if (body.topic !== "cmd/manual" || (!body.fields.l && !body.fields.r)) return;
    const record = { at: Date.now(), order: body.order, status: 0, src: "", seq: -1 };
    motion.push(record);
    motionResponses.push(req.response().then((response) => {
      record.status = response?.status() ?? 0;
      record.src = response?.headers()["x-flybot-src"] ?? "";
      record.seq = Number(response?.headers()["x-flybot-seq"] ?? -1);
    },
      () => { /* leaving the page can cancel the pending request */ }));
  });
  await two.bringToFront();
  const padElement = two.getByRole("slider", { name: "drive pad" });
  await padElement.scrollIntoViewIfNeeded();
  const pad = await padElement.boundingBox();
  assert.ok(pad);
  await two.mouse.move(pad.x + pad.width * .5, pad.y + pad.height * .85);
  await two.mouse.down();
  const held = two.waitForTimeout(2150);
  if (process.env.FLYBOT_NOMINAL_SMOKE === "1") {
    await one.waitForFunction((src) => window.flybotProbe.some((e) =>
      e.name === "cmd/manual" && e.msg?.src === src), driveSender, { timeout: 1500 });
    assert.equal(await send(payload("cmd/manual", { l: .2, r: .2 }, 2, await grant(one))), 409);
    checks.push("competing tab cannot take ownership during sustained drive");
  }
  await held;
  await two.evaluate(() => { window.flybotStopRequests = true; });
  await Promise.all(motionResponses);
  assert.ok(motion.every((m) => m.status !== 202 ||
    m.src === driveSender && Number.isSafeInteger(m.seq) && m.seq >= 0));
  assert.ok(motion.filter((m) => m.status === 202).length >= 18,
    "sustained driving fell below 18 accepted samples, statuses " + motion.map((m) => m.status).join(","));
  lossAt = Date.now();
  await two.close();
  await one.waitForTimeout(750);
  // The stop-ordering case needs a valid initial demand. Wait before
  // issuing it, never retry a refused action.
  await one.waitForFunction(() => {
    const last = window.flybotProbe.filter((e) => e.name === "sensors").slice(-2);
    return last.length === 2 && last.every((e) => typeof e.msg?.d === "number");
  });
  const previousGrant = await grant(one);
  const fresh = await one.waitForFunction((previous) => {
    const latest = window.flybotProbe.filter((e) => e.kind === "grant").at(-1)?.grant;
    return latest && latest !== previous ? latest : false;
  }, previousGrant);
  const oldGrant = String(await fresh.jsonValue());
  assert.equal(await send(payload("cmd/manual", { l: .2, r: .2 }, 2, oldGrant)), 202);
  assert.equal(await send(payload("cmd/manual", { l: 0, r: 0 }, 4, "")), 202);
  assert.equal(await send(payload("cmd/manual", { l: .2, r: .2 }, 3, oldGrant)), 409);
  assert.equal(await send(payload("cmd/manual", { l: .2, r: .2 }, 5, oldGrant)), 409);
  const beforeEstop = await grant(one);
  assert.equal(await send(payload("cmd/mode", { m: "estop" }, 6, "")), 202);
  await status(one, "estop");
  assert.equal(await send(payload("cmd/mode", { m: "manual" }, 7, beforeEstop)), 409);
  checks.push("sustained drive, browser loss, stop ordering and simulator estop");

  privateCheck(await one.content());
  privateCheck(await one.evaluate(() => JSON.stringify({ local: localStorage, session: sessionStorage, stream: window.flybotProbe })));
  privateCheck(JSON.stringify(await context.cookies()));
  assert.equal(sockets, 0, "dashboard opened a WebSocket");
  for (const p of fs.readdirSync(path.join(dashboard, ".next", "static"), { recursive: true, withFileTypes: true })) {
    if (p.isFile()) privateCheck(fs.readFileSync(path.join(p.parentPath, p.name)));
  }
  await Promise.all(responseChecks);
  checks.push("no broker credential in responses, telemetry, page, storage, cookies or client bundles");

  const cookie = async () => {
    const current = (await context.cookies()).find((c) => c.name === "flybot_session")!;
    return current.name + "=" + current.value;
  };
  let rawCookie = await cookie();
  const openFeed = async () => {
    const response = await fetch(web + "/api/live", { headers: { Cookie: rawCookie }, signal: AbortSignal.timeout(5000) });
    assert.equal(response.status, 200);
    const reader = response.body!.getReader();
    assert.equal((await reader.read()).done, false);
    return reader;
  };
  const feed = await openFeed();
  const clockPath = process.env.DASHBOARD_TEST_CLOCK_FILE;
  if (clockPath) {
    fs.writeFileSync(clockPath, String(13 * 3600_000));
    while (!(await feed.read()).done) { /* bounded by request signal */ }
    assert.equal((await context.request.head(web + "/api/live")).status(), 401);
    assert.equal(await send(wrong), 401);
    fs.writeFileSync(clockPath, "0");
    const fresh = await context.request.post(web + "/api/login", {
      headers: { origin: web }, form: { password: login }, maxRedirects: 0,
    });
    assert.equal(fresh.status(), 303);
    rawCookie = await cookie();
    checks.push("session expiry closes stream and rejects commands");
  } else {
    await feed.cancel();
  }
  const logoutFeed = await openFeed();
  const logout = await context.request.post(web + "/api/logout", { headers: { origin: web }, maxRedirects: 0 });
  assert.equal(logout.status(), 303);
  while (!(await logoutFeed.read()).done) { /* bounded by request signal */ }
  const replay = await fetch(web + "/api/commands", { method: "POST",
    headers: { Cookie: rawCookie, Origin: web, "Content-Type": "application/json" }, body: JSON.stringify(wrong) });
  assert.equal(replay.status, 401);
  checks.push("logout promptly closes stream and revokes captured cookie");
  console.log(JSON.stringify({ checks, driveSender, motion, lossAt, ordering }));
} finally {
  if (process.env.SCREEN_DIR)
    fs.writeFileSync(path.join(process.env.SCREEN_DIR, "motion.json"), JSON.stringify({ driveSender, motion, lossAt }));
  const clock = process.env.DASHBOARD_TEST_CLOCK_FILE;
  if (clock) fs.writeFileSync(clock, "0");
  await browser.close();
}
