import type { NextRequest } from "next/server";
import { authenticate, error, NO_STORE, readBody, sameOrigin } from "../../../lib/request";
import { parseIntent } from "../../../lib/commands";
import { hub } from "../../../lib/mqttHub";

export const runtime = "nodejs";

export async function POST(req: NextRequest) {
  const session = authenticate(req);
  if (!session) return error(401, "login required");
  if (process.env.FLYBOT_RESEARCH_ONLY === "1") return error(403, "read-only research session");
  if (!sameOrigin(req)) return error(403, "origin refused");
  if (req.headers.get("content-type")?.split(";")[0] !== "application/json") return error(415, "JSON required");
  const intent = await readBody(req).then((body) => parseIntent(JSON.parse(body))).catch(() => null);
  if (!intent) return error(400, "invalid command");
  const result = hub.command(session, intent, req.signal);
  if (typeof result === "number") return error(result, "command refused");
  // Publication identity only. HTTP acceptance cannot confirm delivery or motion.
  return new Response(null, { status: 202, headers: {
    ...NO_STORE, "X-FlyBot-Src": result.src, "X-FlyBot-Seq": String(result.seq),
  } });
}
