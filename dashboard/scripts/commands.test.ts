import { strict as assert } from "node:assert";
import { randomBytes } from "node:crypto";
import { test } from "node:test";
import { canDrive, parseIntent, validCommand, validSensor } from "../lib/commands.ts";
import { Outbox } from "../lib/contract.ts";
import { activeSession, makeSession, revoke, sessionCurrent, SESSION_HOURS } from "../lib/session.ts";

test("HTTP intent allows command fields and rejects broker metadata and unknown topics", () => {
  const intent = { tab: "a".repeat(32), grant: "b".repeat(24), order: 1, topic: "cmd/manual", fields: { l: 0, r: 1 } };
  assert.deepEqual(parseIntent(intent), intent);
  for (const fields of [{ seq: 1 }, { src: "bot" }, { ttl: 1000 }, { rs: 12 }, { bid: 1 }]) {
    assert.equal(parseIntent({ ...intent, fields }), null);
  }
  for (const topic of ["sensors", "flybot/01/cmd/mode", "__proto__"]) assert.equal(parseIntent({ ...intent, topic }), null);
  assert.equal(parseIntent({ ...intent, qos: 1 }), null);
  assert.equal(parseIntent({ ...intent, order: Infinity }), null);
});

test("only complete sensor frames can supply movement metadata", () => {
  const frame = { v: 2, seq: 0, bid: 1, up: 0, ol: null, or: null, d: 42, lt: null, bat: 7 };
  assert.ok(validSensor(frame));
  for (const bad of [{ bid: 0 }, { bid: 1.5 }, { seq: -1 }, { up: Infinity }, { extra: 2 }, { d: 999 }])
    assert.equal(validSensor({ ...frame, ...bad }), false);
  assert.equal(validSensor({ seq: 1, bid: 1 }), false);
});

test("manual demand needs matching modes, boot and a valid range even on a recent sensor", () => {
  const robot = { m: "manual", bid: 7 };
  const frame = { bid: 7, rangeValid: true };
  assert.ok(canDrive("manual", robot, frame));
  assert.ok(!canDrive("manual", robot, { ...frame, rangeValid: false }));
  assert.ok(!canDrive("manual", robot, { ...frame, bid: 8 }));
  assert.ok(!canDrive("manual", robot, undefined));
  assert.ok(!canDrive("auto", robot, frame));
  assert.ok(!canDrive("manual", { ...robot, m: "estop" }, frame));
});

test("each command is checked against revision 11 schemas", () => {
  const out = new Outbox("dash-012345");
  for (const msg of [out.manual(.2, -.6, { bid: 4, seq: 3 }), out.mode("estop"), out.reward(1), out.sleep(true),
    out.lesion("mb", true), out.setState({ hun: .5 }), out.save("trial"), out.load(), out.reset("all"), out.param("ctrl", "neural")]) {
    assert.ok(validCommand(msg.topic, msg.msg));
    assert.equal(validCommand(msg.topic, { ...msg.msg, retained: true }), false);
  }
  const manual = out.manual(.2, -.6, { bid: 4, seq: 3 });
  for (const l of [-1.01, Infinity, NaN, ".4"]) assert.equal(validCommand(manual.topic, { ...manual.msg, l }), false);
  const state = out.setState({ hun: .5 });
  assert.equal(validCommand(state.topic, { ...state.msg, c: "reset", what: "all" }), false);
  const { hun: _, ...missing } = state.msg;
  assert.equal(validCommand(state.topic, missing), false);
  assert.equal(validCommand("reward", { ...out.reward(1).msg, bid: 42 }), false);
});

test("production session requires a configured independent secret and enforces expiry and revocation", (t) => {
  t.mock.method(Date, "now", () => 1800000000000);
  Object.assign(process.env, { NODE_ENV: "production" });
  process.env.DASHBOARD_PASSWORD = "test-only";
  process.env.DASHBOARD_SESSION_SECRET = "too-short";
  assert.equal(makeSession(), null);
  process.env.DASHBOARD_SESSION_SECRET = "2".repeat(64);
  assert.equal(makeSession(), null);
  process.env.DASHBOARD_SESSION_SECRET = randomBytes(32).toString("hex");
  const token = makeSession()!;
  const session = activeSession(token)!;
  assert.ok(sessionCurrent(session));
  assert.equal(activeSession(token + "0"), undefined);
  assert.equal(activeSession(token, Date.now() + SESSION_HOURS * 3600_000), undefined);
  assert.equal(sessionCurrent(session, Date.now() + SESSION_HOURS * 3600_000), false);
  assert.equal(activeSession(token), undefined);
  const other = makeSession()!;
  revoke(activeSession(other)!);
  assert.equal(activeSession(other), undefined);
});
