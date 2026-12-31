"use client";

import { useEffect, useState } from "react";
import { AlertTriangle } from "lucide-react";
import { apiFetch, formatBytes } from "@/lib/api";
import { ConnectionStatusBadge } from "@/components/ConnectionStatusBadge";

interface StorageDb {
  id: string;
  name: string;
  role: string;
  host_display: string;
  database_name: string;
  storage_used_bytes: number;
  storage_limit_bytes: number;
  utilization_pct: number;
  table_count: number;
  row_count_estimate: number;
  alert_level: string;
  status: string;
}

interface StorageResponse {
  total_used_bytes: number;
  total_limit_bytes: number;
  utilization_pct: number;
  neon_free_account_cap_bytes: number;
  databases: StorageDb[];
}

export default function StoragePage() {
  const [storage, setStorage] = useState<StorageResponse | null>(null);

  useEffect(() => {
    apiFetch<StorageResponse>("/v1/analytics/storage").then(setStorage);
  }, []);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-white">Storage Monitoring</h1>
        <p className="text-sm text-slate-400">
          Track per-database and aggregate storage against configured capacities and Neon Free-plan limits (20 GB account cap).
        </p>
      </div>

      {storage && (
        <div className="card p-6 space-y-3">
          <div className="flex flex-wrap justify-between gap-4 text-sm">
            <div>
              <div className="text-xs text-slate-400">Aggregate Storage Used</div>
              <div className="text-2xl font-semibold text-white">
                {formatBytes(storage.total_used_bytes)}{" "}
                <span className="text-sm font-normal text-slate-400">/ {formatBytes(storage.total_limit_bytes)}</span>
              </div>
            </div>
            <div className="text-right">
              <div className="text-xs text-slate-400">Neon Free Account-Wide Cap</div>
              <div className="text-sm font-medium text-emerald-300">{formatBytes(storage.neon_free_account_cap_bytes)}</div>
            </div>
          </div>
          <div className="h-2.5 rounded-full bg-slate-800 overflow-hidden">
            <div
              className={`h-full ${
                storage.utilization_pct >= 95
                  ? "bg-rose-500"
                  : storage.utilization_pct >= 80
                  ? "bg-amber-500"
                  : "bg-emerald-500"
              }`}
              style={{ width: `${Math.min(100, storage.utilization_pct)}%` }}
            />
          </div>
          <div className="text-xs text-slate-400">{storage.utilization_pct}% of configured aggregate capacity utilized</div>
        </div>
      )}

      <div className="card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-800 bg-slate-900/50 text-xs text-slate-400">
              <tr>
                <th className="px-4 py-3">Database</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Used / Limit</th>
                <th className="px-4 py-3">Utilization</th>
                <th className="px-4 py-3">Tables</th>
                <th className="px-4 py-3">Est. Rows</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {!storage || storage.databases.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-slate-400">
                    No databases connected yet.
                  </td>
                </tr>
              ) : (
                storage.databases.map((db) => (
                  <tr key={db.id}>
                    <td className="px-4 py-3">
                      <div className="font-medium text-white flex items-center gap-2">
                        {db.name}
                        {db.alert_level !== "ok" && <AlertTriangle className="h-3.5 w-3.5 text-amber-400" />}
                      </div>
                      <div className="font-mono text-[11px] text-slate-500">{db.database_name}</div>
                    </td>
                    <td className="px-4 py-3"><ConnectionStatusBadge status={db.status} /></td>
                    <td className="px-4 py-3 text-xs text-slate-300">
                      {formatBytes(db.storage_used_bytes)} / {formatBytes(db.storage_limit_bytes)}
                    </td>
                    <td className="px-4 py-3 w-40">
                      <div className="flex items-center gap-2">
                        <div className="flex-1 h-1.5 rounded-full bg-slate-800 overflow-hidden">
                          <div
                            className={`h-full ${
                              db.alert_level === "critical"
                                ? "bg-rose-500"
                                : db.alert_level === "warning"
                                ? "bg-amber-500"
                                : "bg-emerald-500"
                            }`}
                            style={{ width: `${Math.min(100, db.utilization_pct)}%` }}
                          />
                        </div>
                        <span className="text-xs text-slate-400 w-10 text-right">{db.utilization_pct}%</span>
                      </div>
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-300">{db.table_count}</td>
                    <td className="px-4 py-3 text-xs text-slate-300">{db.row_count_estimate.toLocaleString()}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
