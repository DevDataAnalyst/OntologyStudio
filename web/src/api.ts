// The REST API client. Every call goes through here; the web app talks to nothing else.
import { session } from "./auth";
import type { Job } from "./types";

export class ApiError extends Error {
  constructor(public status: number, message: string, public detail?: unknown) {
    super(message);
  }
}

function message(detail: unknown, fallback: string): string {
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object" && "message" in detail) return String((detail as any).message);
  return fallback;
}

export async function api<T = any>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const headers: Record<string, string> = { ...(init.headers as Record<string, string>) };
  const t = session.token();
  if (t) headers["Authorization"] = `Bearer ${t}`;
  const dbx = session.databricks();
  if (dbx) headers["X-Databricks-Token"] = dbx;
  let body = init.body;
  if (init.json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(init.json);
  }
  const r = await fetch(path, { ...init, headers, body });
  const type = r.headers.get("content-type") || "";
  const data = type.includes("json") ? await r.json() : await r.text();
  if (!r.ok) {
    const detail = typeof data === "object" ? (data as any).detail : data;
    throw new ApiError(r.status, message(detail, `${r.status} ${r.statusText}`), detail);
  }
  return data as T;
}

export const post = <T = any>(path: string, json?: unknown) => api<T>(path, { method: "POST", json: json ?? {} });

/** Poll a job until it ends. onTick gets each state so the screen can show progress. */
export async function waitForJob(id: number, onTick: (j: Job) => void, signal?: AbortSignal): Promise<Job> {
  for (;;) {
    const j = await api<Job>(`/api/jobs/${id}`);
    onTick(j);
    if (["succeeded", "failed", "cancelled"].includes(j.status)) return j;
    if (signal?.aborted) return j;
    await new Promise((res) => setTimeout(res, 800));
  }
}

export function enc(s: string) {
  return encodeURIComponent(s);
}
