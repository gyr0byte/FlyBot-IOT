import { NextRequest, NextResponse } from "next/server";
import { activeSession, COOKIE } from "./lib/session";
import { NO_STORE } from "./lib/request";

export function proxy(req: NextRequest) {
  const { pathname } = req.nextUrl;
  if (pathname === "/login" || pathname === "/api/login") return NextResponse.next();
  if (activeSession(req.cookies.get(COOKIE)?.value)) return NextResponse.next();
  if (pathname.startsWith("/api/")) return NextResponse.json({ error: "login required" }, { status: 401, headers: NO_STORE });
  const host = req.headers.get("host") ?? req.nextUrl.host;
  const base = process.env.DASHBOARD_ORIGIN ||
    (/^[a-z0-9.[\]:-]+$/i.test(host) ? req.nextUrl.protocol + "//" + host : req.nextUrl.origin);
  return NextResponse.redirect(new URL("/login", base), { status: 307, headers: NO_STORE });
}

export const config = { matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"] };
