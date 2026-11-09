// Checks on everything a browser sends us.
import { MAX_QUESTION } from "../config";

/** A usable question: non-empty text of at most MAX_QUESTION characters. */
export const validQuestion = (q: unknown): q is string => typeof q === "string" && q.trim() !== "" && q.length <= MAX_QUESTION;

/** A replay speed the UI may ask for: a number from 1 to 5, or null. */
export const validSpeed = (v: unknown) => (typeof v === "number" && v >= 1 && v <= 5 ? v : null);

/** Last chat turns for the engineer ("di che squadra è?" needs the previous question): at most 6, plain text, bounded. */
export function cleanHistory(h: unknown): { role: "user" | "assistant"; content: string }[] {
  if (!Array.isArray(h)) return [];
  return h
    .filter((m) => (m?.role === "user" || m?.role === "assistant") && typeof m.content === "string" && m.content.trim())
    .slice(-6)
    .map((m) => ({ role: m.role, content: m.content.slice(0, MAX_QUESTION) }));
}

/** File name of a generated wav (what the tts creates), or null: nothing else is forwarded to the tts. */
export const audioName = (pathname: string) => /^\/api\/audio\/([0-9a-f]{12}\.wav)$/.exec(pathname)?.[1] ?? null;
