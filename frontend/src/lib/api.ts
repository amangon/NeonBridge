export const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem("nb_access_token");
}

export function setStoredToken(token: string | null) {
  if (typeof window === "undefined") return;
  if (token) {
    localStorage.setItem("nb_access_token", token);
  } else {
    localStorage.removeItem("nb_access_token");
  }
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export async function apiFetch<T = unknown>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const token = getStoredToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string> | undefined),
  };
  if (token && !headers.Authorization) {
    headers.Authorization = `Bearer ${token}`;
  }

  const res = await fetch(`${API_URL}${path}`, {
    ...options,
    headers,
  });

  if (res.status === 204) {
    return undefined as T;
  }

  let data: unknown = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }

  if (!res.ok) {
    const detail =
      data && typeof data === "object" && "detail" in data
        ? String((data as { detail: unknown }).detail)
        : `Request failed with status ${res.status}`;
    throw new ApiError(detail, res.status);
  }

  return data as T;
}

export function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const i = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  const val = bytes / Math.pow(1024, i);
  return `${val >= 100 || i === 0 ? val.toFixed(0) : val.toFixed(2)} ${units[i]}`;
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "Never";
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

export interface User {
  id: string;
  email: string;
  full_name: string;
  company: string;
  role: string;
  plan: string;
  is_active: boolean;
  is_verified: boolean;
  max_connections: number;
  rate_limit_per_min: number;
  routing_strategy: string;
  default_connection_id: string | null;
  created_at: string;
}

export interface DatabaseConnection {
  id: string;
  name: string;
  role: string;
  shard_index: number | null;
  host_display: string;
  port_display: number;
  database_name: string;
  ssl_mode: string;
  is_enabled: boolean;
  status: string;
  last_error: string | null;
  last_checked_at: string | null;
  latency_ms: number | null;
  storage_used_bytes: number;
  storage_limit_bytes: number;
  table_count: number;
  row_count_estimate: number;
  pg_version: string | null;
  notes: string;
  tags: string;
  created_at: string;
  updated_at: string;
}

export interface ApiKeyItem {
  id: string;
  name: string;
  key_prefix: string;
  scopes: string;
  allowed_connection_ids: string;
  rate_limit_per_min: number;
  is_revoked: boolean;
  revoked_at: string | null;
  last_used_at: string | null;
  request_count: number;
  created_at: string;
}

export interface ApiKeySecret extends ApiKeyItem {
  api_key: string;
  unified_endpoint: string;
}
