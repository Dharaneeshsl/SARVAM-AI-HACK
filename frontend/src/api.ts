export type Lang = "ta" | "hi" | "en";
export type Body = {
  kind: "reschedule" | "book"; user_name: string; business: string; phone: string; callback: string; service: string; language: Lang;
  current_date: string | null; current_time: string | null; date_from: string; date_to: string; time_from: string; time_to: string;
};
export type Slot = { date: string; time: string };
export type Task = {
  id: string; created: number; status: string; body: Body;
  result: { outcome: string; reason: string; slot: Slot | null } | null;
  call: { id: string; channel: "phone" | "browser"; status: string; token: string | null } | null;
};
export type Ev = { id: number; call_id: string | null; ts: number; type: string; data: any };

export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message); }
}

export async function api<T = any>(path: string, method = "GET", body?: unknown): Promise<T> {
  const form = body instanceof FormData;
  let r: Response;
  try {
    r = await fetch("/api" + path, { method, headers: body && !form ? { "Content-Type": "application/json" } : undefined, body: form ? body : body ? JSON.stringify(body) : undefined });
  } catch {
    throw new ApiError("Can't reach CallPilot. Check your connection and try again.", 0);
  }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) {
    if (r.status === 401 && path !== "/session") window.dispatchEvent(new Event("signed-out"));
    const m = Array.isArray(d.detail) ? d.detail.map((x: any) => String(x.msg).replace(/^Value error, /, "")).join(". ") : d.detail;
    throw new ApiError(m || "Something went wrong. Try again.", r.status);
  }
  return d;
}

export const LANGS: Record<Lang, string> = { ta: "Tamil", hi: "Hindi", en: "English" };
const day = (d: string) => new Date(d + "T00:00");
export const fmtDate = (d: string, long = false) => day(d).toLocaleDateString("en-IN", { weekday: long ? "long" : "short", day: "numeric", month: long ? "long" : "short" });
export const fmtTime = (t: string) => new Date("2000-01-01T" + t).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" }).toUpperCase();
export const fmtWindow = (b: Body) =>
  `${fmtDate(b.date_from)}${b.date_to !== b.date_from ? " to " + fmtDate(b.date_to) : ""}, ${fmtTime(b.time_from)} to ${fmtTime(b.time_to)}`;
export const title = (b: Body) => `${b.kind === "reschedule" ? "Move" : "Book"} ${b.service}${/appointment/i.test(b.service) ? "" : " appointment"}, ${b.business}`;

export const REASONS: Record<string, string> = {
  confirmed_by_business: "They confirmed the booking on the call.",
  not_acknowledged: "You approved the slot, but they never clearly said it was booked. Call them to check.",
  hung_up: "They hung up before anything was agreed.",
  silence: "The line went quiet.",
  too_long: "The call reached its time limit.",
  stopped_by_user: "You stopped the call.",
  approval_timeout: "You didn't answer in time, so they were told not to book anything.",
  no_slots: "They had no suitable times.",
  wrong_number: "It was the wrong number. Check it before you call again.",
  refused: "They wouldn't handle this by phone.",
  voicemail: "A recording answered.",
  not_understood: "CallPilot couldn't understand them well enough to continue.",
  busy: "The line was busy.", no_answer: "Nobody answered.", could_not_connect: "The call couldn't be connected.",
  cancelled: "The call was cancelled.", nobody_joined: "Nobody opened the call link.",
  server_restart: "CallPilot restarted during the call.", connection_lost: "The connection dropped.", internal_error: "CallPilot had a problem and ended the call.",
};
export const OUTCOMES: Record<string, string> = {
  ready: "Ready to call", calling: "On a call", booked: "Booked", failed: "Not booked", cancelled: "Stopped", unverified: "Check with them",
};
