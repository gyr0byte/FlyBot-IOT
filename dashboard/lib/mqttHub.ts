import "server-only";
import { randomBytes } from "node:crypto";
import mqtt, { type MqttClient } from "mqtt";
import { type Json, type Outgoing, nameOf, topic, PUBLISH, SUBSCRIBE } from "./contract";
import { type Intent, canDrive, object, validStatus, validSensor, validCommand } from "./commands";
import { mqttConfig } from "./serverEnv";
import { type Session, sessionCurrent } from "./session";

const SNAPSHOTS = new Set(["status", "brain/status", "brain/weights", "cmd/mode"]);
const MANUAL_TTL = 300, GRANT_MS = 225, SENSOR_MS = 250;
const encoder = new TextEncoder();
type Telemetry = { kind: "mqtt"; name: string; msg: Json; retained: boolean };
interface Tab {
  id: string; src: string; session: Session; started: number;
  send: (chunk: Uint8Array) => boolean; close: () => void;
  seq: Record<string, number>; order: number; lastMove: number;
  moveTokens: number; refillAt: number;
}

class Hub {
  private client: MqttClient | null = null;
  private tabs = new Map<string, Tab>();
  private snapshots = new Map<string, Telemetry>();
  private grants = new Map<string, number>();
  private clock: ReturnType<typeof setInterval> | undefined;
  private counter = randomBytes(3).readUIntBE(0, 3);
  private owner: Tab | null = null;
  private sensor: { seq: number; bid: number; up: number; rangeValid: boolean; at: number } | undefined;
  private mode: unknown;
  private grantAfter = 0;
  private pendingMode?: { src: string; seq: number };
  private inflight = 0;
  private ready = false;
  private nextConnect: ReturnType<typeof setTimeout> | undefined;
  private idle: ReturnType<typeof setTimeout> | undefined;
  private config = mqttConfig();

  private connect() {
    if (this.client || this.nextConnect || !this.tabs.size) return;
    if (!this.config.password) return;
    const client = mqtt.connect(this.config.url, {
      username: this.config.username, password: this.config.password,
      protocolVersion: 4, clean: true, queueQoSZero: false, reconnectPeriod: 0, connectTimeout: 5000,
      clientId: "flybot-" + this.config.robotId + "-web-" + randomBytes(4).toString("hex"),
    });
    this.client = client;
    const offline = () => {
      if (this.client !== client) return;
      this.client = null;
      this.ready = false;
      this.inflight = 0;
      this.sensor = undefined;
      this.snapshots.clear();
      this.mode = undefined;
      this.pendingMode = undefined;
      this.fence();
      this.broadcast({ kind: "broker", online: false });
      client.end(true);
      this.nextConnect = setTimeout(() => { this.nextConnect = undefined; this.connect(); }, 2000);
    };
    client.on("close", offline);
    client.on("error", offline);
    client.on("connect", () => {
      client.subscribe(SUBSCRIBE.map((n) => topic(n, this.config.robotId)), { qos: 1 }, (err, granted) => {
        if (err || granted?.length !== SUBSCRIBE.length || granted.some((g) => g.qos > 1)) return offline();
        if (this.client !== client) return;
        this.ready = true;
        this.broadcast({ kind: "broker", online: true });
        this.tick();
      });
    });
    client.on("message", (full, payload, packet) => {
      if (this.client !== client) return;
      const name = nameOf(full, this.config.robotId);
      if (!name || !SUBSCRIBE.some((n) => n === name) || payload.length > 48 * 1024) return;
      if (!payload.length) {
        this.snapshots.delete(name);
        if (name === "cmd/mode") { this.mode = undefined; this.fence(); }
        if (SNAPSHOTS.has(name)) this.broadcast({ kind: "clear", name });
        return;
      }
      let msg: Json;
      try { const value = JSON.parse(payload.toString()); if (!object(value)) return; msg = value; }
      catch { return; }
      if (name === "status") {
        if (!validStatus(msg)) return;
        const old = this.snapshots.get("status")?.msg;
        if (msg.st === "offline" || old?.bid !== msg.bid || old?.m !== msg.m) {
          this.fence();
          if (msg.st === "offline" || old && old.bid !== msg.bid) {
            this.mode = undefined;
            this.pendingMode = undefined;
          }
        }
      }
      if (name === "sensors") {
        if (packet.retain || !validSensor(msg)) return;
        const prior = this.sensor;
        if (prior && prior.bid !== msg.bid) {
          this.mode = undefined;
          this.pendingMode = undefined;
          this.fence();
        } else if (prior && (msg.up < prior.up || ((msg.seq - prior.seq) >>> 0) >= 0x80000000 ||
                   msg.seq === prior.seq)) return;
        this.sensor = { seq: msg.seq, bid: msg.bid, up: msg.up, rangeValid: msg.d !== null, at: performance.now() };
      }
      if (name === "cmd/mode") {
        if (!validCommand("cmd/mode", msg)) {
          this.mode = undefined;
          this.fence();
          return;
        }
        const pending = this.pendingMode;
        if (pending && msg.src === pending.src && msg.seq === pending.seq) this.pendingMode = undefined;
        if (!this.pendingMode && this.mode !== msg.m) {
          this.mode = msg.m;
          this.fence();
        }
      }
      const event: Telemetry = { kind: "mqtt", name, msg, retained: packet.retain };
      if (SNAPSHOTS.has(name)) this.snapshots.set(name, event);
      this.broadcast(event);
    });
  }

  get online() { return this.ready && !!this.client?.connected; }

  private frame(event: object) { return encoder.encode("data: " + JSON.stringify(event) + "\n\n"); }

  private send(tab: Tab, chunk: Uint8Array) {
    if (!sessionCurrent(tab.session) || !tab.send(chunk)) this.remove(tab);
  }

  private broadcast(event: object) {
    const frame = this.frame(event);
    for (const tab of this.tabs.values()) this.send(tab, frame);
  }

  private fence() {
    this.sensor = undefined;
    this.grants.clear();
    this.owner = null;
  }

  private remove(tab: Tab) {
    if (!this.tabs.delete(tab.id)) return;
    if (this.owner === tab) this.fence();
    tab.close();
    if (!this.tabs.size && this.clock) {
      clearInterval(this.clock);
      this.clock = undefined;
      this.grants.clear();
      this.idle = setTimeout(() => {
        this.idle = undefined;
        if (!this.tabs.size) this.client?.stream.destroy();
      }, 30_000);
    }
  }

  private tick() {
    const now = performance.now();
    for (const [id, at] of this.grants) if (now - at > GRANT_MS) this.grants.delete(id);
    for (const tab of this.tabs.values()) if (!sessionCurrent(tab.session)) this.remove(tab);
    if (!this.tabs.size) return;
    const grant = this.online && this.sensor && now >= this.grantAfter && now - this.sensor.at <= SENSOR_MS ? randomBytes(12).toString("hex") : "";
    if (grant) this.grants.set(grant, now);
    this.broadcast({ kind: "grant", grant });
  }

  stream(session: Session, signal: AbortSignal): ReadableStream<Uint8Array> | null {
    if (!sessionCurrent(session) || signal.aborted || this.tabs.size >= 32 ||
        [...this.tabs.values()].filter((t) => t.session === session).length >= 6) return null;
    let tab: Tab;
    const cancel = () => this.remove(tab);
    return new ReadableStream<Uint8Array>({
      start: (controller) => {
        if (this.idle) { clearTimeout(this.idle); this.idle = undefined; }
        tab = {
          session, id: randomBytes(16).toString("hex"),
          src: "dash-" + ((this.counter++ & 0xffffff).toString(16).padStart(6, "0")),
          started: performance.now(), seq: {}, order: 0, lastMove: -Infinity,
          moveTokens: 2, refillAt: performance.now(),
          send: (chunk) => {
            if ((controller.desiredSize ?? 0) < chunk.byteLength) return false;
            controller.enqueue(chunk);
            return true;
          },
          close: () => {
            signal.removeEventListener("abort", cancel);
            try { controller.close(); } catch { /* already cancelled */ }
          },
        };
        this.tabs.set(tab.id, tab);
        signal.addEventListener("abort", cancel, { once: true });
        this.send(tab, this.frame({ kind: "tab", id: tab.id, src: tab.src, robotId: this.config.robotId }));
        this.send(tab, this.frame({ kind: "broker", online: this.online }));
        for (const event of this.snapshots.values()) this.send(tab, this.frame({ ...event, retained: true }));
        if (!this.clock) this.clock = setInterval(() => this.tick(), 75);
        this.connect();
      },
      cancel,
    }, { highWaterMark: 128 * 1024, size: (chunk) => chunk.byteLength });
  }

  command(session: Session, intent: Intent, signal: AbortSignal): number | { src: string; seq: number } {
    if (!sessionCurrent(session)) return 401;
    const tab = this.tabs.get(intent.tab);
    if (!tab || tab.session !== session || signal.aborted) return 409;
    const client = this.client;
    if (!client || !this.online) return 503;
    const kind = intent.topic, fields = intent.fields, now = performance.now();
    const manual = kind === "cmd/manual", mode = kind === "cmd/mode";
    const stop = manual && fields.l === 0 && fields.r === 0;
    const estop = mode && fields.m === "estop";
    const spec = PUBLISH[kind], seq = tab.seq[kind] ?? 0;
    const frame = stop || estop ? undefined : this.sensor;
    if ((manual || mode) && !stop && !estop && (!frame || now - frame.at > SENSOR_MS)) return 409;
    const msg = { ...fields, ...(manual ? { ttl: MANUAL_TTL } : {}),
      ...(manual || mode ? { rs: frame?.seq ?? 0, bid: frame?.bid ?? 0 } : {}),
      v: spec.v, seq, up: Math.floor(now - tab.started), src: tab.src };
    if (!validCommand(kind, msg)) return 400;
    if (this.pendingMode && (manual && !stop || mode && !estop)) return 409;
    if ((manual || mode) && !(stop || estop) && intent.order <= tab.order) return 409;
    if ((manual || mode) && !(stop || estop)) {
      const at = this.grants.get(intent.grant);
      if (at === undefined || now - at > GRANT_MS) return 409;
    }
    if (manual && !stop) {
      const robot = this.snapshots.get("status")?.msg;
      if (!canDrive(this.mode, robot, frame) ||
          this.owner && this.owner !== tab && now - this.owner.lastMove < MANUAL_TTL) return 409;
      tab.moveTokens = Math.min(2, tab.moveTokens + (now - tab.refillAt) * 0.012);
      tab.refillAt = now;
      if (tab.moveTokens < 1) return 429;
    }
    if (!manual && !estop) {
      const times = session.commandTimes;
      while (times.length && times[0] < now - 1000) times.shift();
      if (times.length >= 15) return 429;
      times.push(now);
    }
    if (stop || estop) {
      this.fence();
      tab.order = Math.max(tab.order, intent.order);
    }
    // Even a stop cannot bypass the socket's buffer limit. Revoke earlier movement
    // first, so an undeliverable stop leaves the edge to expire the last command.
    if ((spec.qos && this.inflight >= (estop ? 17 : 16)) || (!estop && client.stream.writableNeedDrain))
      return 503;
    if (mode && !estop) this.fence();
    if (mode) {
      this.mode = undefined;
      this.pendingMode = { src: tab.src, seq };
    }
    if (manual && !stop) { this.owner = tab; tab.lastMove = now; tab.moveTokens--; }
    if (manual || mode) tab.order = Math.max(tab.order, intent.order);
    tab.seq[kind] = (seq + 1) >>> 0;
    this.publish(client, { topic: kind, msg, qos: spec.qos, retain: spec.retain });
    if (stop) this.grantAfter = now + 75;
    return { src: tab.src, seq };
  }

  private publish(client: MqttClient, command: Outgoing) {
    if (command.qos) this.inflight++;
    client.publish(topic(command.topic, this.config.robotId), JSON.stringify(command.msg),
      { qos: command.qos, retain: command.retain }, (error) => {
        if (this.client !== client) return;
        if (command.qos) this.inflight--;
        if (error) client.stream.destroy();
      });
  }
}

const globals = globalThis as typeof globalThis & { flybotMqttHub?: Hub };
export const hub = globals.flybotMqttHub ??= new Hub();
