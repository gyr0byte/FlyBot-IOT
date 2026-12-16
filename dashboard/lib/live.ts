// Authenticated dashboard telemetry and control. MQTT is owned by the Node server.
// React re-renders at most 4 times a second (version counter, plan step 9.7); charts read the
// rolling buffers directly on their own redraw timer.
import { Json, Outbox, Outgoing, SensorPoint } from "./contract";

export interface EventItem { t: number; kind: string; text: string }

const HISTORY_MS = 60_000;

export class Live {
  readonly outbox = new Outbox();
  sender = "–";
  private stream: EventSource | null = null;
  private tab = "";
  private grant = "";
  private order = 0;
  private movePending = false;
  private stopPending = 0;
  private awaitingGrant = false;
  private modeAfterStop?: { command: Outgoing; order: number; mode: string | null; expires: number };
  private checking = false;
  robotId = "01";
  broker: "connecting" | "online" | "offline" = "connecting";
  status: Json | null = null;          // robot status (retained)
  brainStatus: Json | null = null;     // brain/status (retained)
  brainState: Json | null = null;      // brain/state, 5 Hz
  weights: Json | null = null;         // brain/weights (retained)
  mode: string | null = null;          // cmd/mode (retained)
  lastSensors: Json | null = null;
  driveEpoch = 0;
  lastMotor: Json | null = null;
  sensors: SensorPoint[] = [];
  events: EventItem[] = [];
  received = 0;
  version = 0;
  private dirty = false;
  private listeners = new Set<() => void>();
  private timer: ReturnType<typeof setInterval> | null = null;
  private retry: ReturnType<typeof setTimeout> | null = null;

  connect() {
    this.disconnect();
    const stream = new EventSource("/api/live");
    this.stream = stream;
    stream.onmessage = ({ data }) => {
      if (this.stream !== stream) return;
      const event = JSON.parse(data);
      switch (event.kind) {
        case "tab": this.tab = event.id; this.sender = event.src; this.robotId = event.robotId;
          this.order = 0; this.touch(); break;
        case "broker": if (event.online) { this.broker = "online"; this.touch(); } else this.offline(); break;
        case "grant":
          this.grant = event.grant;
          if (this.grant && this.awaitingGrant && !this.stopPending) {
            this.awaitingGrant = false;
            const next = this.modeAfterStop;
            this.modeAfterStop = undefined;
            if (next && next.order === this.order && next.mode === this.mode && next.expires > performance.now())
              this.send(next.command, next.order);
          }
          break;
        case "mqtt": this.onMessage(event.name, event.msg, event.retained); break;
        case "clear":
          if (event.name === "cmd/mode") this.mode = null;
          if (event.name === "status") this.status = null;
          if (event.name === "brain/status") this.brainStatus = null;
          if (event.name === "brain/weights") this.weights = null;
          this.touch(); break;
      }
    };
    stream.onerror = async () => {
      if (this.stream !== stream) return;
      this.tab = "";
      this.offline();
      if (this.checking) return;
      this.checking = true;
      try {
        const response = await fetch("/api/live", { method: "HEAD", cache: "no-store" });
        if (this.stream === stream && response.status === 401) {
          stream.close();
          window.location.assign("/login");
          return;
        }
      } catch { /* EventSource will reconnect when the network returns */ }
      finally { this.checking = false; }
      if (this.stream === stream && stream.readyState === EventSource.CLOSED && !this.retry)
        this.retry = setTimeout(() => { if (this.stream === stream) this.connect(); }, 1000);
    };
    this.timer = setInterval(() => {
      if (this.dirty) {
        this.dirty = false;
        this.version++;
        this.listeners.forEach((l) => l());
      }
    }, 250);
  }

  disconnect() {
    if (this.timer) clearInterval(this.timer);
    if (this.retry) clearTimeout(this.retry);
    this.retry = null;
    this.stream?.close();
    this.stream = null;
    this.tab = "";
    this.offline();
  }

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };

  getVersion = () => this.version;

  publish(o: Outgoing) {
    if (!this.tab || this.broker !== "online") {
      if (o.topic !== "cmd/manual") { this.addEvent("refused", "Broker offline"); this.touch(); }
      return false;
    }
    const manual = o.topic === "cmd/manual";
    const moving = manual && (o.msg.l !== 0 || o.msg.r !== 0);
    if (moving && (this.movePending || !this.grant || this.mode !== "manual" ||
        typeof this.lastSensors?.d !== "number")) return false;
    const order = ++this.order;
    if (o.topic === "cmd/mode") {
      this.modeAfterStop = undefined;
      if (o.msg.m !== "estop" && (this.stopPending || this.awaitingGrant)) {
        // A mode button pressed just after release is a new intent. Wait for a
        // server grant after the release instead of sending a revoked grant.
        this.modeAfterStop = { command: o, order, mode: this.mode, expires: performance.now() + 400 };
        return true;
      }
    }
    this.send(o, order);
    return true;
  }

  private send(o: Outgoing, order: number) {
    const manual = o.topic === "cmd/manual";
    const moving = manual && (o.msg.l !== 0 || o.msg.r !== 0);
    if (moving) this.movePending = true;
    if (manual && !moving) { this.stopPending = order; this.awaitingGrant = true; }
    const fields = stripCommon(o.msg, ["ttl", "rs", "bid"]);
    const tab = this.tab;
    void fetch("/api/commands", {
      method: "POST", headers: { "Content-Type": "application/json" }, cache: "no-store",
      body: JSON.stringify({ tab, grant: this.grant, order, topic: o.topic, fields }),
      signal: AbortSignal.timeout(moving ? 180 : 600),
    }).then((r) => {
      if (this.tab !== tab) return;
      if (r.status === 401) window.location.assign("/login");
      if (!manual) {
        this.addEvent(r.ok ? "sent" : "refused", o.topic + (r.ok ? " " + JSON.stringify(fields) : " (" + r.status + ")"));
        this.touch();
      }
    }).catch(() => {
      if (!manual && this.tab === tab) { this.addEvent("refused", o.topic + " delivery unknown"); this.touch(); }
    }).finally(() => {
      if (moving) this.movePending = false;
      if (this.tab === tab && this.stopPending === order) this.stopPending = 0;
    });
  }

  private touch() { this.dirty = true; }

  private resetDrive() {
    this.driveEpoch++;
    this.lastSensors = null;
    this.modeAfterStop = undefined;
    this.grant = "";
  }

  private offline() {
    this.resetDrive();
    this.broker = "offline";
    this.grant = "";
    this.stopPending = 0;
    this.awaitingGrant = false;
    this.modeAfterStop = undefined;
    this.mode = null;
    this.status = this.brainStatus = this.brainState = this.weights = null;
    this.touch();
  }

  private addEvent(kind: string, text: string) {
    this.events.unshift({ t: Date.now(), kind, text });
    if (this.events.length > 30) this.events.length = 30;
  }

  private onMessage(name: string, msg: Json, retained: boolean) {
    this.received++;
    const now = Date.now();
    switch (name) {
      case "sensors": {
        if (this.lastSensors && this.lastSensors.bid !== msg.bid) this.resetDrive();
        this.lastSensors = msg;
        this.sensors.push({ t: now, ol: msg.ol as number | null, or: msg.or as number | null, d: msg.d as number | null,
          lt: msg.lt as number | null });
        const cutoff = now - HISTORY_MS;
        while (this.sensors.length > 1600 || (this.sensors.length && this.sensors[0].t < cutoff)) this.sensors.shift();
        break;
      }
      case "status":
        if (msg.st === "offline" || this.status?.m !== msg.m ||
            this.lastSensors && this.lastSensors.bid !== msg.bid) this.resetDrive();
        this.status = msg;
        if (!retained || msg.st === "offline") this.addEvent("robot", `status ${msg.st}`);
        break;
      case "brain/status": this.brainStatus = msg; break;
      case "brain/state": this.brainState = msg; break;
      case "brain/weights": this.weights = msg; break;
      case "cmd/mode": this.resetDrive(); this.mode = msg.m as string; if (!retained) this.addEvent("mode", `${msg.m} (${msg.src})`); break;
      case "cmd/motor": this.lastMotor = msg; break;
      case "events": this.addEvent("event", `${msg.e} ${JSON.stringify(stripCommon(msg, ["e"]))}`); break;
      case "reward": this.addEvent("reward", `${msg.r === 1 ? "reward" : "punish"} from ${msg.src}`); break;
      case "cmd/sleep": if (!retained) this.addEvent("sleep", `${msg.s ? "sleep" : "wake"} (${msg.why})`); break;
    }
    this.touch();
  }
}

function stripCommon(m: Json, extra: string[] = []): Json {
  const out: Json = {};
  for (const [k, v] of Object.entries(m)) if (!["v", "seq", "up", "bid", "src", ...extra].includes(k)) out[k] = v;
  return out;
}

export const live: Live | null = typeof window === "undefined" ? null : new Live();
