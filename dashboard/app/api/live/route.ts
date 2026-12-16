import type { NextRequest } from "next/server";
import { authenticate, error, NO_STORE } from "../../../lib/request";
import { hub } from "../../../lib/mqttHub";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export function HEAD(req: NextRequest) {
  return new Response(null, { status: authenticate(req) ? 204 : 401, headers: NO_STORE });
}

export function GET(req: NextRequest) {
  const session = authenticate(req);
  if (!session) return error(401, "login required");
  if (process.env.FLYBOT_RESEARCH_ONLY === "1") return error(403, "read-only research session");
  const body = hub.stream(session, req.signal);
  if (!body) return error(429, "too many telemetry connections");
  return new Response(body, { headers: {
    "Content-Type": "text/event-stream",
    "Cache-Control": "no-store, no-transform",
    "X-Accel-Buffering": "no",
  } });
}
