"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

interface UsageData {
  by_operation: { operation: string; count: number; avg_latency_ms: number }[];
  by_status: { status: string; count: number }[];
}

export default function AnalyticsPage() {
  const [data, setData] = useState<UsageData | null>(null);

  useEffect(() => {
    apiFetch<UsageData>("/v1/analytics/usage").then(setData);
  }, []);

  const totalOps = data?.by_operation.reduce((s, x) => s + x.count, 0) || 1;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-white">Usage Analytics</h1>
        <p className="text-sm text-slate-400">Breakdown of gateway operations, latencies, and response outcomes.</p>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <div className="card p-6 space-y-4">
          <h2 className="text-sm font-semibold text-white">Requests by Operation</h2>
          {!data || data.by_operation.length === 0 ? (
            <p className="text-xs text-slate-500">No gateway operations recorded yet.</p>
          ) : (
            <div className="space-y-3">
              {data.by_operation.map((op) => {
                const pct = Math.round((op.count / totalOps) * 100);
                return (
                  <div key={op.operation}>
                    <div className="flex justify-between text-xs mb-1">
                      <span className="uppercase font-medium text-slate-200">{op.operation}</span>
                      <span className="text-slate-400">
                        {op.count} reqs • avg {op.avg_latency_ms} ms
                      </span>
                    </div>
                    <div className="h-2 rounded-full bg-slate-800 overflow-hidden">
                      <div className="h-full bg-emerald-500" style={{ width: `${pct}%` }} />
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <div className="card p-6 space-y-4">
          <h2 className="text-sm font-semibold text-white">Requests by Status</h2>
          {!data || data.by_status.length === 0 ? (
            <p className="text-xs text-slate-500">No status data yet.</p>
          ) : (
            <div className="space-y-3">
              {data.by_status.map((st) => (
                <div key={st.status} className="flex items-center justify-between rounded-lg bg-slate-900/60 border border-slate-800 px-4 py-3 text-sm">
                  <span className="capitalize text-slate-200">{st.status}</span>
                  <span className="font-semibold text-white">{st.count}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
