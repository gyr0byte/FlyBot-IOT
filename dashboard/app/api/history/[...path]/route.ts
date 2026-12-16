// Proxy to the logger's read-only API (python -m flybot_brain.logger api), behind the dashboard login.
import { NextRequest, NextResponse } from "next/server";
import { env } from "../../../../lib/serverEnv";
import { authenticate, error, NO_STORE } from "../../../../lib/request";

export const dynamic = "force-dynamic";
const ALLOWED = new Set(["research", "health", "sensors", "events", "latency", "trials", "timeline", "reliability"]);

export async function GET(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  if (!authenticate(req)) return error(401, "login required");
  const { path } = await ctx.params;
  if (path.length !== 1 || !ALLOWED.has(path[0])) return error(404, "unknown");
  const base = env("LOGGER_API_URL", "http://127.0.0.1:8000");
  try {
    const r = await fetch(`${base}/api/${path[0]}${req.nextUrl.search}`, { cache: "no-store" });
    return new NextResponse(await r.text(), { status: r.status, headers: { ...NO_STORE, "Content-Type": "application/json" } });
  } catch {
    return error(502, "logger API not reachable");
  }
}
