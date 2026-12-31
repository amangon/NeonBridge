"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Database,
  Gauge,
  HardDrive,
  HeartPulse,
  KeyRound,
  PlusCircle,
} from "lucide-react";
import { apiFetch, DatabaseConnection, formatBytes } from "@/lib/api";
import { ConnectionStatusBadge } from "@/components/ConnectionStatusBadge";

interface Overview {
  total_connected_databases: number;
  active_connections: number;
  failed_connections: number;
  max_connections: number;
  total_storage_used_bytes: number;
  total_storage_capacity_bytes: number;
  storage_utilization_pct: number;
  api_requests: number;
  error_requests: number;
  error_rate_pct: number;
  avg_query_latency_ms: number;
  connection_health_pct: number;
  active_api_keys: number;
  unified_endpoint: string;
}

export default function DashboardOverviewPage() {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [connections, setConnections] = useState<DatabaseConnection[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([
      apiFetch<Overview>("/v1/analytics/overview"),
      apiFetch<DatabaseConnection[]>("/v1/connections"),
    ])
      .then(([ov, conns]) => {
        setOverview(ov);
        setConnections(conns);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load dashboard"));
  }, []);

  const kpis = overview
    ? [
        { label: "Total Connected Databases", value: `${overview.total_connected_databases} / ${overview.max_connections}`, icon: Database, color: "text-sky-400" },
        { label: "Active Connections", value: String(overview.active_connections), icon: CheckCircle2, color: "text-emerald-400" },
        { label: "Failed Connections", value: String(overview.failed_connections), icon: AlertTriangle, color: overview.failed_connections > 0 ? "text-rose-400" : "text-slate-400" },
        { label: "Total Storage Used", value: formatBytes(overview.total_storage_used_bytes), icon: HardDrive, color: "text-violet-400" },
        { label: "Total Storage Capacity", value: formatBytes(overview.total_storage_capacity_bytes), icon: HardDrive, color: "text-slate-300" },
        { label: "API Requests", value: overview.api_requests.toLocaleString(), icon: Activity, color: "text-emerald-400" },
        { label: "Query Latency (avg)", value: `${overview.avg_query_latency_ms} ms`, icon: Gauge, color: "text-amber-400" },
        { label: "Error Rate", value: `${overview.error_rate_pct}%`, icon: AlertTriangle, color: overview.error_rate_pct > 5 ? "text-rose-400" : "text-emerald-400" },
        { label: "Connection Health", value: `${overview.connection_health_pct}%`, icon: HeartPulse, color: "text-emerald-400" },
      ]
    : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-white">Dashboard Overview</h1>
          <p className="text-sm text-slate-400">Monitor your connected Neon PostgreSQL databases and unified gateway.</p>
        </div>
        <div className="flex gap-2">
          <Link href="/dashboard/api-keys" className="btn-secondary">
            <KeyRound className="h-4 w-4" /> Manage API Keys
          </Link>
          <Link href="/dashboard/connections/new" className="btn-primary">
            <PlusCircle className="h-4 w-4" /> Add Neon DB
          </Link>
        </div>
      </div>

      {error && <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-300">{error}</div>}

      {overview && (
        <div className="card p-4 flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="text-xs font-medium uppercase tracking-wider text-slate-400">Unified API Endpoint</div>
            <div className="mt-1 font-mono text-sm text-emerald-300">{overview.unified_endpoint}</div>
          </div>
          <div className="flex items-center gap-4 text-xs text-slate-400">
            <span>Active Keys: <strong className="text-white">{overview.active_api_keys}</strong></span>
            <span>Storage Utilized: <strong className="text-white">{overview.storage_utilization_pct}%</strong></span>
          </div>
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {kpis.map((k) => {
          const Icon = k.icon;
          return (
            <div key={k.label} className="card p-5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-slate-400">{k.label}</span>
                <Icon className={`h-4 w-4 ${k.color}`} />
              </div>
              <div className="mt-2 text-2xl font-semibold text-white">{k.value}</div>
            </div>
          );
        })}
      </div>

      <div className="card overflow-hidden">
        <div className="flex items-center justify-between border-b border-slate-800 px-5 py-4">
          <h2 className="text-sm font-semibold text-white">Connected Databases</h2>
          <Link href="/dashboard/connections" className="text-xs text-emerald-400 hover:text-emerald-300">
            View all →
          </Link>
        </div>
        {connections.length === 0 ? (
          <div className="p-8 text-center">
            <Database className="mx-auto h-8 w-8 text-slate-600" />
            <p className="mt-2 text-sm text-slate-400">No Neon databases connected yet.</p>
            <Link href="/dashboard/connections/new" className="btn-primary mt-4 inline-flex">
              Connect your first database
            </Link>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-800 bg-slate-900/50 text-xs text-slate-400">
                <tr>
                  <th className="px-5 py-3">Name</th>
                  <th className="px-5 py-3">Role</th>
                  <th className="px-5 py-3">Host / DB</th>
                  <th className="px-5 py-3">Status</th>
                  <th className="px-5 py-3">Latency</th>
                  <th className="px-5 py-3">Storage</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {connections.slice(0, 8).map((c) => (
                  <tr key={c.id} className="hover:bg-slate-900/40">
                    <td className="px-5 py-3 font-medium text-white">{c.name}</td>
                    <td className="px-5 py-3 text-slate-300 capitalize">{c.role}</td>
                    <td className="px-5 py-3 font-mono text-xs text-slate-400">
                      {c.host_display}/{c.database_name}
                    </td>
                    <td className="px-5 py-3"><ConnectionStatusBadge status={c.status} /></td>
                    <td className="px-5 py-3 text-slate-300">{c.latency_ms != null ? `${c.latency_ms} ms` : "—"}</td>
                    <td className="px-5 py-3 text-slate-300">
                      {formatBytes(c.storage_used_bytes)} / {formatBytes(c.storage_limit_bytes)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
