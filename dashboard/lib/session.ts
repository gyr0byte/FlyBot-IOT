import { createHmac, randomBytes, timingSafeEqual } from "node:crypto";

export const COOKIE = "flybot_session";
export const SESSION_HOURS = 12;
export interface Session { id: string; expires: number; commandTimes: number[] }
const globals = globalThis as typeof globalThis & { flybotSessions?: Map<string, Session> };
const sessions = globals.flybotSessions ??= new Map();

function secret() {
  const value = process.env.DASHBOARD_SESSION_SECRET ?? "";
  if (value === process.env.DASHBOARD_PASSWORD) return "";
  if (process.env.NODE_ENV === "production") {
    return /^[0-9a-f]{64}$/i.test(value) && new Set(value.toLowerCase()).size >= 12 &&
      !/^(.{1,16})\1+$/.test(value.toLowerCase()) ? value : "";
  }
  return value || (process.env.DASHBOARD_PASSWORD ? "development:" + process.env.DASHBOARD_PASSWORD : "");
}

function mac(data: string, key: string) {
  return createHmac("sha256", key).update(data).digest("hex");
}

export function makeSession(now = Date.now()): string | null {
  const key = secret();
  if (!key) return null;
  for (const [id, s] of sessions) if (s.expires <= now) sessions.delete(id);
  if (sessions.size >= 1024) return null;
  const id = randomBytes(16).toString("hex"), expires = now + SESSION_HOURS * 3600_000;
  sessions.set(id, { id, expires, commandTimes: [] });
  const prefix = expires + "." + id;
  return prefix + "." + mac(prefix, key);
}

export function activeSession(value: string | undefined, now = Date.now()): Session | undefined {
  const key = secret(), match = /^(\d{13})\.([0-9a-f]{32})\.([0-9a-f]{64})$/.exec(value ?? "");
  if (!key || !match) return;
  if (!timingSafeEqual(Buffer.from(match[3], "hex"), Buffer.from(mac(match[1] + "." + match[2], key), "hex"))) return;
  const session = sessions.get(match[2]);
  return session?.expires === +match[1] && sessionCurrent(session, now) ? session : undefined;
}

export function sessionCurrent(session: Session, now = Date.now()): boolean {
  if (sessions.get(session.id) !== session) return false;
  if (session.expires > now) return true;
  sessions.delete(session.id);
  return false;
}

export function revoke(session: Session) { sessions.delete(session.id); }

export function passwordOk(given: string): boolean {
  const password = process.env.DASHBOARD_PASSWORD;
  if (!password) return false;
  const digest = (v: string) => createHmac("sha256", "flybot-password-check").update(v).digest();
  return timingSafeEqual(digest(password), digest(given));
}
