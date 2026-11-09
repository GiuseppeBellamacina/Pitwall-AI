import { timingSafeEqual } from "node:crypto";
import { AUTH } from "../config";

/** Constant-time Basic auth check; browsers resend the credentials on the WebSocket upgrade too. */
export function authorized(req: Request) {
  if (!AUTH) return true;
  const got = Buffer.from(req.headers.get("authorization") ?? "");
  const want = Buffer.from(AUTH);
  return got.length === want.length && timingSafeEqual(got, want);
}
