import { authorizationHeaders } from "./auth";
export const params = new URLSearchParams(location.search);
export const mid = params.get("memory") || "";
export const role = params.get("role");
const token = location.hash.slice(1);
const cloud = !!document.querySelector('meta[name="cloud-app"]');
export const headers: Record<string, string> = token
  ? { Authorization: "Bearer " + token }
  : sessionStorage.getItem("snowglobe-access-token")
    ? { Authorization: "Bearer " + sessionStorage.getItem("snowglobe-access-token") }
    : {};
const rewrite = (value: string) => cloud && !role && value.startsWith("/api/") && !value.startsWith("/api/org/") ? "/api/org" + value : value;
export const url = (id: string, route = "") => rewrite("/api/memories/" + id + route);
export async function api<T = Memory>(
  endpoint: string,
  data?: unknown,
  method = data === undefined ? "GET" : "POST",
): Promise<T> {
  const auth = cloud && !role ? await authorizationHeaders() : headers;
  const r = await fetch(rewrite(endpoint), {
    method,
    headers: { ...auth, "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  if (!r.ok) {
    const e = await r.json().catch(() => ({}));
    throw Error(
      typeof e.detail === "string"
        ? e.detail
        : "Check your inputs and local service (" + r.status + ")",
    );
  }
  return r.status === 204 ? (undefined as T) : await r.json();
}
export const requestHeaders = async () => cloud && !role ? authorizationHeaders() : headers;
export type Input = {
  id: string;
  kind: string;
  name: string;
  author: string;
  offset_seconds?: number | null;
  status?: string;
  confidence?: number;
  manual?: number;
  registered?: number;
  selected?: number;
  landmarks?: number;
  exclusive?: number;
  issue?: string;
  duplicates?: number;
  weak?: number;
  duration?: number;
};
export type Summary = {
  cloud_error?: string;
  registered: number;
  points: number;
  strong: number;
  observed: number;
  error_px?: number;
  groups?: Record<string, number>[];
};
export type Memory = {
  transfers?: { author: string; percent: number }[];
  id: string;
  name: string;
  event_date: string;
  description: string;
  created_at: string;
  items: Input[];
  metrics: Summary;
  quality: string;
  status: string;
  stage: string;
  message: string;
  progress: number | null;
  activity?: {
    started?: string;
    since?: string;
    done?: number;
    total?: number;
    unit?: string;
    poses?: number;
    rate?: number;
    eta_seconds?: number;
  };
  error: string;
  start_seconds: number;
  requested_duration: number;
  credits?: string;
};
export const watch = (id: string) => "/viewer?memory=" + id;
