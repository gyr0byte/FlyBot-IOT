import type { Json, PublishTopic } from "./contract";
import status from "../../docs/schemas/status.schema.json" with { type: "json" };
import sensors from "../../docs/schemas/sensors.schema.json" with { type: "json" };
import manual from "../../docs/schemas/cmd-manual.schema.json" with { type: "json" };
import mode from "../../docs/schemas/cmd-mode.schema.json" with { type: "json" };
import reward from "../../docs/schemas/reward.schema.json" with { type: "json" };
import control from "../../docs/schemas/brain-control.schema.json" with { type: "json" };
import sleep from "../../docs/schemas/brain-sleep.schema.json" with { type: "json" };

type Schema = {
  type?: string | string[]; const?: unknown; enum?: unknown[];
  minimum?: number; maximum?: number; pattern?: string; minLength?: number; maxLength?: number;
  properties?: Record<string, Schema>; required?: string[]; additionalProperties?: boolean; propertyNames?: Schema;
  allOf?: Schema[]; anyOf?: Schema[]; if?: Schema; then?: Schema; else?: Schema; not?: Schema;
};
const schemas: Record<PublishTopic, Schema> = {
  "cmd/manual": manual, "cmd/mode": mode, reward, "brain/control": control, "brain/sleep": sleep,
};
export function object(value: unknown): value is Json {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

// The assertions used by revision 11 commands and sensors.
function conforms(s: Schema, value: unknown): boolean {
  if (s.type && ![s.type].flat().some((type) =>
    type === "object" ? object(value) :
    type === "integer" ? Number.isSafeInteger(value) :
    type === "null" ? value === null : type === "number" ? Number.isFinite(value) : typeof value === type)) return false;
  if (Object.hasOwn(s, "const") && s.const !== value || s.enum && !s.enum.includes(value)) return false;
  if (typeof value === "number" && (!Number.isFinite(value) ||
      value < (s.minimum ?? -Infinity) || value > (s.maximum ?? Infinity))) return false;
  if (typeof value === "string" && (s.pattern && !new RegExp(s.pattern).test(value) ||
      [...value].length < (s.minLength ?? 0) || [...value].length > (s.maxLength ?? Infinity))) return false;
  if (object(value)) {
    if (s.required?.some((k) => !Object.hasOwn(value, k))) return false;
    if (s.propertyNames && Object.keys(value).some((k) => !conforms(s.propertyNames!, k))) return false;
    if (s.additionalProperties === false && Object.keys(value).some((k) => !Object.hasOwn(s.properties ?? {}, k))) return false;
    for (const [k, rule] of Object.entries(s.properties ?? {})) {
      if (Object.hasOwn(value, k) && !conforms(rule, value[k])) return false;
    }
  }
  if (s.allOf?.some((rule) => !conforms(rule, value))) return false;
  if (s.anyOf && !s.anyOf.some((rule) => conforms(rule, value))) return false;
  if (s.not && conforms(s.not, value)) return false;
  const conditional = s.if ? (conforms(s.if, value) ? s.then : s.else) : undefined;
  return !conditional || conforms(conditional, value);
}

export function validStatus(message: Json) { return conforms(status, message); }

export function validSensor(message: Json): message is Json & { bid: number; seq: number; up: number } {
  return conforms(sensors, message);
}

// A missing echo is valid telemetry, but cannot authorize a new drive command.
// The edge still decides whether the reference survived any intervening transition.
export function canDrive(mode: unknown, robot: Json | undefined, frame?: { bid: number; rangeValid: boolean }) {
  return mode === "manual" && robot?.m === "manual" && !!frame?.rangeValid && robot.bid === frame.bid;
}

export interface Intent { tab: string; order: number; grant: string; topic: PublishTopic; fields: Json }
const metadata = new Set(["v", "seq", "up", "src", "bid", "ttl", "rs"]);
export function parseIntent(value: unknown): Intent | null {
  if (!object(value) || Object.keys(value).length !== 5 || typeof value.topic !== "string" ||
      !Object.hasOwn(schemas, value.topic) || typeof value.tab !== "string" || !/^[0-9a-f]{32}$/.test(value.tab) ||
      typeof value.grant !== "string" || !/^(?:[0-9a-f]{24})?$/.test(value.grant) ||
      typeof value.order !== "number" || !Number.isSafeInteger(value.order) || value.order < 1 ||
      !object(value.fields) || Object.keys(value.fields).some((key) => metadata.has(key))) return null;
  return { tab: value.tab, grant: value.grant, order: value.order, topic: value.topic as PublishTopic, fields: value.fields };
}

export function validCommand(topic: PublishTopic, message: Json) {
  return conforms(schemas[topic], message);
}
