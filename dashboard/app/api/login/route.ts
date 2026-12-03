import { NextRequest, NextResponse } from "next/server";
import { COOKIE, SESSION_HOURS, makeSession, passwordOk, revoke } from "../../../lib/session";
import { authenticate, error, NO_STORE, readBody, sameOrigin } from "../../../lib/request";

const globals = globalThis as typeof globalThis & { flybotLoginFailures?: number[] };
const failures = globals.flybotLoginFailures ??= [];

function seeOther(location: string) {
  return new NextResponse(null, { status: 303, headers: { ...NO_STORE, Location: location } });
}

export async function POST(req: NextRequest) {
  if (!sameOrigin(req)) return error(403, "origin refused");
  if (req.headers.get("content-type")?.split(";")[0] !== "application/x-www-form-urlencoded")
    return error(415, "form required");
  const body = await readBody(req).catch(() => null);
  if (body === null) return error(400, "invalid form");
  const now = Date.now();
  while (failures.length && failures[0] <= now - 60_000) failures.shift();
  if (failures.length >= 20) return error(429, "try again later");
  if (!passwordOk(new URLSearchParams(body).get("password") ?? "")) {
    failures.push(now);
    return seeOther("/login?error=1");
  }
  const old = authenticate(req);
  if (old) revoke(old);
  const session = makeSession();
  if (!session) return error(503, "login unavailable");
  const res = seeOther("/");
  res.cookies.set(COOKIE, session, { httpOnly: true, sameSite: "lax", path: "/",
    maxAge: SESSION_HOURS * 3600, secure: process.env.DASHBOARD_ORIGIN?.startsWith("https://") || req.nextUrl.protocol === "https:" });
  return res;
}
