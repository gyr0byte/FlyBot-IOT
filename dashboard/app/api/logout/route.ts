import { NextRequest, NextResponse } from "next/server";
import { COOKIE, revoke } from "../../../lib/session";
import { authenticate, error, NO_STORE, sameOrigin } from "../../../lib/request";

export function POST(req: NextRequest) {
  if (!sameOrigin(req)) return error(403, "origin refused");
  const session = authenticate(req);
  if (session) revoke(session);
  const res = new NextResponse(null, { status: 303, headers: { ...NO_STORE, Location: "/login" } });
  res.cookies.delete(COOKIE);
  return res;
}
