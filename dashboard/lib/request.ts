import type { NextRequest } from "next/server";
import { activeSession, COOKIE } from "./session";

export const NO_STORE = { "Cache-Control": "no-store" };
export function error(status: number, message: string) {
  return Response.json({ error: message }, { status, headers: NO_STORE });
}
export const authenticate = (req: NextRequest) => activeSession(req.cookies.get(COOKIE)?.value);

export function sameOrigin(req: NextRequest) {
  const origin = req.headers.get("origin");
  const expected = process.env.DASHBOARD_ORIGIN ||
    req.nextUrl.protocol + "//" + (req.headers.get("host") ?? req.nextUrl.host);
  return origin === expected && req.headers.get("sec-fetch-site") !== "cross-site";
}

export async function readBody(req: Request, limit = 2048): Promise<string> {
  const length = Number(req.headers.get("content-length") ?? "0");
  if (!Number.isSafeInteger(length) || length < 0 || length > limit || !req.body) throw new Error("body size");
  const reader = req.body.getReader(), decoder = new TextDecoder("utf-8", { fatal: true });
  let expired = false, size = 0, text = "";
  const deadline = setTimeout(() => { expired = true; void reader.cancel().catch(() => {}); }, 1000);
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (expired) throw new Error("body timeout");
      if (done) return text + decoder.decode();
      size += value.byteLength;
      if (size > limit) throw new Error("body size");
      text += decoder.decode(value, { stream: true });
    }
  } finally {
    clearTimeout(deadline);
    void reader.cancel().catch(() => {});
  }
}
