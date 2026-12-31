"use client";

import { useEffect, useState } from "react";
import { ShieldCheck } from "lucide-react";
import { apiFetch, formatBytes } from "@/lib/api";

interface AdminOverview {
  total_users: number;
  active_users: number;
  total_connections: number;
  connected_databases: number;
  failed_databases: number;
  total_api_keys: number;
  total_requests: number;
  error_requests: number;
  avg_latency_ms: number;
  total_storage_used_bytes: number;
  total_storage_capacity_bytes: number;
  service_status: string;
}

interface AdminUser {
  id: string;
  email: string;
  full_name: string;
  role: string;
  plan: string;
  is_active: boolean;
  max_connections: number;
  rate_limit_per_min: number;
  connection_count: number;
  api_key_count: number;
  total_requests: number;
}

export default function AdminDashboardPage() {
  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [error, setError] = useState("");

  const load = () => {
    Promise.all([
      apiFetch<AdminOverview>("/v1/admin/overview"),
      apiFetch<AdminUser[]>("/v1/admin/users"),
    ])
      .then(([ov, us]) => {
        setOverview(ov);
        setUsers(us);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Admin access denied"));
  };

  useEffect(() => {
    load();
  }, []);

  const toggleActive = async (u: AdminUser) => {
    await apiFetch(`/v1/admin/users/${u.id}`, {
      method: "PATCH",
      body: JSON.stringify({ is_active: !u.is_active }),
    });
    load();
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2.5">
        <ShieldCheck className="h-6 w-6 text-amber-400" />
        <div>
          <h1 className="text-2xl font-semibold text-white">Platform Admin Console</h1>
          <p className="text-sm text-slate-400">
            Manage users, quotas, and platform health. Database passwords and API keys are never visible to admins.
          </p>
        </div>
      </div>

      {error && <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-300">{error}</div>}

      {overview && (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div className="card p-5">
            <div className="text-xs text-slate-400">Users (Active / Total)</div>
            <div className="mt-1 text-2xl font-semibold text-white">{overview.active_users} / {overview.total_users}</div>
          </div>
          <div className="card p-5">
            <div className="text-xs text-slate-400">Connections (OK / Failed / Total)</div>
            <div className="mt-1 text-2xl font-semibold text-white">
              {overview.connected_databases} / {overview.failed_databases} / {overview.total_connections}
            </div>
          </div>
          <div className="card p-5">
            <div className="text-xs text-slate-400">Requests (Errors / Total)</div>
            <div className="mt-1 text-2xl font-semibold text-white">{overview.error_requests} / {overview.total_requests}</div>
          </div>
          <div className="card p-5">
            <div className="text-xs text-slate-400">Storage Used / Status</div>
            <div className="mt-1 text-lg font-semibold text-white">
              {formatBytes(overview.total_storage_used_bytes)} •{" "}
              <span className="capitalize text-emerald-400">{overview.service_status}</span>
            </div>
          </div>
        </div>
      )}

      <div className="card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-800 bg-slate-900/50 text-xs text-slate-400">
              <tr>
                <th className="px-4 py-3">User</th>
                <th className="px-4 py-3">Role / Plan</th>
                <th className="px-4 py-3">DBs</th>
                <th className="px-4 py-3">API Keys</th>
                <th className="px-4 py-3">Requests</th>
                <th className="px-4 py-3">Rate Limit</th>
                <th className="px-4 py-3 text-right">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {users.map((u) => (
                <tr key={u.id}>
                  <td className="px-4 py-3">
                    <div className="font-medium text-white">{u.full_name}</div>
                    <div className="text-xs text-slate-400">{u.email}</div>
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-300 uppercase">{u.role} / {u.plan}</td>
                  <td className="px-4 py-3 text-xs text-slate-300">{u.connection_count} / {u.max_connections}</td>
                  <td className="px-4 py-3 text-xs text-slate-300">{u.api_key_count}</td>
                  <td className="px-4 py-3 text-xs text-slate-300">{u.total_requests}</td>
                  <td className="px-4 py-3 text-xs text-slate-300">{u.rate_limit_per_min}/min</td>
                  <td className="px-4 py-3 text-right">
                    <button onClick={() => toggleActive(u)} className="btn-secondary px-2.5 py-1 text-xs">
                      {u.is_active ? "Suspend" : "Activate"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
