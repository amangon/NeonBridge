"use client";

import { useEffect, useState } from "react";
import { apiFetch, formatDate } from "@/lib/api";

interface LogEntry {
  id: string;
  operation: string;
  table_name: string | null;
  query_preview: string;
  status: string;
  http_status: number;
  rows_affected: number;
  latency_ms: number;
  error_message: string | null;
  created_at: string;
}

export default function LogsPage() {
  const [items, setItems] = useState<LogEntry[]>([]);
  const [total, setTotal] = useState(0);
  const [statusFilter, setStatusFilter] = useState("");

  useEffect(() => {
    const qs = statusFilter ? `?limit=100&status=${encodeURIComponent(statusFilter)}` : "?limit=100";
    apiFetch<{ total: number; items: LogEntry[] }>(`/v1/analytics/logs${qs}`).then((res) => {
      setTotal(res.total);
      setItems(res.items);
    });
  }, [statusFilter]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-white">Query Logs</h1>
          <p className="text-sm text-slate-400">Sanitized execution logs ({total} total). Secrets are automatically scrubbed.</p>
        </div>
        <select className="input w-44" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
          <option value="">All statuses</option>
          <option value="success">Success</option>
          <option value="degraded">Degraded</option>
          <option value="error">Error</option>
          <option value="blocked">Blocked</option>
        </select>
      </div>

      <div className="card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 bg-slate-900/50 text-slate-400">
              <tr>
                <th className="px-4 py-3">Time</th>
                <th className="px-4 py-3">Op</th>
                <th className="px-4 py-3">Table / Preview</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Rows</th>
                <th className="px-4 py-3">Latency</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {items.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-slate-400">
                    No query logs recorded yet.
                  </td>
                </tr>
              ) : (
                items.map((l) => (
                  <tr key={l.id} className="hover:bg-slate-900/40">
                    <td className="px-4 py-3 whitespace-nowrap text-slate-400">{formatDate(l.created_at)}</td>
                    <td className="px-4 py-3 uppercase font-medium text-sky-300">{l.operation}</td>
                    <td className="px-4 py-3 font-mono text-slate-300 max-w-md truncate">
                      {l.query_preview}
                      {l.error_message && <div className="text-rose-400 font-sans">{l.error_message}</div>}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`rounded-full px-2 py-0.5 capitalize ${
                          l.status === "success"
                            ? "bg-emerald-500/15 text-emerald-300"
                            : l.status === "degraded"
                            ? "bg-amber-500/15 text-amber-300"
                            : "bg-rose-500/15 text-rose-300"
                        }`}
                      >
                        {l.status}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-slate-300">{l.rows_affected}</td>
                    <td className="px-4 py-3 text-slate-300">{l.latency_ms} ms</td>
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
