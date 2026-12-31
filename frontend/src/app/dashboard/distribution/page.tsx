"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Compass, GitBranch, RefreshCw } from "lucide-react";
import { apiFetch, formatBytes } from "@/lib/api";
import { ConnectionStatusBadge } from "@/components/ConnectionStatusBadge";

interface ShardStat {
  id: string;
  name: string;
  role: string;
  shard_index: number | null;
  status: string;
  tracked_records: number;
  distribution_share_pct: number;
  storage_used_bytes: number;
  storage_limit_bytes: number;
  storage_pct: number;
  circuit: { state: string; failure_count: number };
}

interface DistOverview {
  routing_strategy: string;
  total_shards: number;
  enabled_shards: number;
  active_live_pools: number;
  max_active_pools: number;
  total_tracked_records: number;
  shards: ShardStat[];
}

interface SchemaConsistency {
  in_sync: boolean;
  drift_detected: boolean;
  known_versions: string[];
  shards: { connection_id: string; name: string; applied_versions: string[]; missing_versions: string[]; in_sync: boolean }[];
}

interface RebalanceJob {
  id: string;
  status: string;
  total_keys_evaluated: number;
  keys_to_move: number;
  summary: string;
  created_at: string;
}

export default function DistributionPage() {
  const [overview, setOverview] = useState<DistOverview | null>(null);
  const [consistency, setConsistency] = useState<SchemaConsistency | null>(null);
  const [jobs, setJobs] = useState<RebalanceJob[]>([]);
  const [locTable, setLocTable] = useState("invoices");
  const [locKey, setLocKey] = useState("org_42");
  const [located, setLocated] = useState<{ target_shard_name: string; pruned_shards_skipped: number; strategy: string } | null>(null);
  const [simResult, setSimResult] = useState<{ total_keys_evaluated: number; keys_to_move: number } | null>(null);
  const [migVer, setMigVer] = useState("");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const load = () => {
    Promise.all([
      apiFetch<DistOverview>("/v1/distribution/overview"),
      apiFetch<SchemaConsistency>("/v1/distribution/schema-consistency"),
      apiFetch<RebalanceJob[]>("/v1/distribution/jobs"),
    ])
      .then(([ov, sc, jb]) => {
        setOverview(ov);
        setConsistency(sc);
        setJobs(jb);
      })
      .catch((e) => setErr(e instanceof Error ? e.message : "Failed to load distribution metrics"));
  };

  useEffect(() => {
    load();
  }, []);

  const locate = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr("");
    try {
      const res = await apiFetch<NonNullable<typeof located>>(
        `/v1/distribution/locate?table=${encodeURIComponent(locTable)}&partition_key=${encodeURIComponent(locKey)}`
      );
      setLocated(res);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Locate failed");
    }
  };

  const simulate = async () => {
    setErr("");
    const res = await apiFetch<NonNullable<typeof simResult>>("/v1/distribution/simulate", { method: "POST" });
    setSimResult(res);
  };

  const planRebalance = async () => {
    setErr("");
    const job = await apiFetch<RebalanceJob>("/v1/distribution/rebalance", { method: "POST" });
    setMsg(job.summary);
    load();
  };

  const recordMigration = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!migVer.trim()) return;
    await apiFetch("/v1/distribution/migrations/record", {
      method: "POST",
      body: JSON.stringify({ version: migVer.trim(), status: "applied" }),
    });
    setMigVer("");
    setMsg("Migration version recorded across registered shards.");
    load();
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-white flex items-center gap-2">
            <GitBranch className="h-6 w-6 text-emerald-400" /> Distribution & Sharding
          </h1>
          <p className="text-sm text-slate-400">
            Consistent hash ring, shard pruning, rebalancing jobs, and schema migration consistency across Neon shards.
          </p>
        </div>
        <button onClick={load} className="btn-secondary text-xs">
          <RefreshCw className="h-3.5 w-3.5" /> Refresh
        </button>
      </div>

      {err && <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-300">{err}</div>}
      {msg && <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-300">{msg}</div>}

      {overview && (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div className="card p-5">
            <div className="text-xs text-slate-400">Routing Strategy</div>
            <div className="mt-1 text-xl font-semibold text-emerald-400 capitalize">{overview.routing_strategy}</div>
          </div>
          <div className="card p-5">
            <div className="text-xs text-slate-400">Shards (Enabled / Total)</div>
            <div className="mt-1 text-xl font-semibold text-white">{overview.enabled_shards} / {overview.total_shards}</div>
          </div>
          <div className="card p-5">
            <div className="text-xs text-slate-400">Active LRU Pools</div>
            <div className="mt-1 text-xl font-semibold text-white">{overview.active_live_pools} / {overview.max_active_pools}</div>
          </div>
          <div className="card p-5">
            <div className="text-xs text-slate-400">Tracked Records</div>
            <div className="mt-1 text-xl font-semibold text-white">{overview.total_tracked_records.toLocaleString()}</div>
          </div>
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-2">
        <form onSubmit={locate} className="card p-5 space-y-3">
          <div className="text-sm font-semibold text-white flex items-center gap-2">
            <Compass className="h-4 w-4 text-emerald-400" /> Shard Pruning / Route Locator
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <input className="input text-xs" required placeholder="table" value={locTable} onChange={(e) => setLocTable(e.target.value)} />
            <input className="input text-xs" placeholder="partition_key" value={locKey} onChange={(e) => setLocKey(e.target.value)} />
            <button type="submit" className="btn-primary text-xs">Locate Shard</button>
          </div>
          {located && (
            <div className="rounded-lg bg-slate-900 border border-slate-800 p-3 text-xs text-slate-200">
              Routed directly to <strong className="text-emerald-300">{located.target_shard_name}</strong>{" "}
              (skipped {located.pruned_shards_skipped} shard{located.pruned_shards_skipped === 1 ? "" : "s"} via {located.strategy} routing).
            </div>
          )}
        </form>

        <div className="card p-5 space-y-3">
          <div className="text-sm font-semibold text-white">Rebalancing Simulator & Jobs</div>
          <div className="flex flex-wrap gap-2">
            <button onClick={simulate} className="btn-secondary text-xs">Simulate Rebalance</button>
            <button onClick={planRebalance} className="btn-primary text-xs">Create Rebalance Job</button>
          </div>
          {simResult && (
            <div className="text-xs text-slate-300">
              Evaluated <strong>{simResult.total_keys_evaluated}</strong> keys —{" "}
              <strong className="text-amber-300">{simResult.keys_to_move}</strong> would move on the consistent hash ring.
            </div>
          )}
          {jobs.length > 0 && (
            <div className="space-y-1.5 pt-2">
              {jobs.slice(0, 3).map((j) => (
                <div key={j.id} className="flex justify-between rounded bg-slate-900/60 border border-slate-800 px-3 py-1.5 text-xs">
                  <span className="text-slate-300 truncate">{j.summary}</span>
                  <span className="text-emerald-400 uppercase ml-2">{j.status}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {overview && (
        <div className="card overflow-hidden">
          <div className="px-5 py-3.5 border-b border-slate-800 text-sm font-semibold text-white">
            Per-Shard Distribution & Health
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-900/60 text-slate-400">
                <tr>
                  <th className="px-4 py-2.5">Shard</th>
                  <th className="px-4 py-2.5">Status / Circuit</th>
                  <th className="px-4 py-2.5">Tracked Records</th>
                  <th className="px-4 py-2.5">Key Share</th>
                  <th className="px-4 py-2.5">Storage</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {overview.shards.map((s) => (
                  <tr key={s.id}>
                    <td className="px-4 py-2.5 font-medium text-white">{s.name}</td>
                    <td className="px-4 py-2.5">
                      <ConnectionStatusBadge status={s.status} />
                      <span className="ml-2 text-slate-500">circuit: {s.circuit.state}</span>
                    </td>
                    <td className="px-4 py-2.5 text-slate-200">{s.tracked_records}</td>
                    <td className="px-4 py-2.5 w-44">
                      <div className="flex items-center gap-2">
                        <div className="flex-1 h-1.5 rounded-full bg-slate-800 overflow-hidden">
                          <div className="h-full bg-emerald-500" style={{ width: `${Math.min(100, s.distribution_share_pct)}%` }} />
                        </div>
                        <span className="text-slate-400 w-10 text-right">{s.distribution_share_pct}%</span>
                      </div>
                    </td>
                    <td className="px-4 py-2.5 text-slate-300">
                      {formatBytes(s.storage_used_bytes)} / {formatBytes(s.storage_limit_bytes)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {consistency && (
        <div className="card p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2 text-sm font-semibold text-white">
              {consistency.in_sync ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-400" />
              ) : (
                <AlertTriangle className="h-4 w-4 text-amber-400" />
              )}
              Schema Migration Consistency
            </div>
            <form onSubmit={recordMigration} className="flex gap-2">
              <input className="input py-1 text-xs w-40" placeholder="e.g. v001_billing" value={migVer} onChange={(e) => setMigVer(e.target.value)} />
              <button type="submit" className="btn-secondary py-1 px-3 text-xs">Record Applied</button>
            </form>
          </div>
          <div className="text-xs text-slate-400">
            Status: <strong className={consistency.in_sync ? "text-emerald-400" : "text-amber-300"}>{consistency.in_sync ? "All shards in sync" : "Schema drift detected"}</strong> • Versions: {consistency.known_versions.join(", ") || "None recorded"}
          </div>
        </div>
      )}
    </div>
  );
}
