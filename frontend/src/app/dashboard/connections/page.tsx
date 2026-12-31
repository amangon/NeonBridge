"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Activity, PlugZap, PlusCircle, Trash2, Unplug } from "lucide-react";
import { apiFetch, DatabaseConnection, formatBytes, formatDate } from "@/lib/api";
import { ConnectionStatusBadge } from "@/components/ConnectionStatusBadge";

export default function ConnectionsPage() {
  const [connections, setConnections] = useState<DatabaseConnection[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ type: "ok" | "err"; msg: string } | null>(null);

  const load = async () => {
    try {
      const data = await apiFetch<DatabaseConnection[]>("/v1/connections");
      setConnections(data);
    } catch (err) {
      setFeedback({ type: "err", msg: err instanceof Error ? err.message : "Failed to load connections" });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const handleTest = async (conn: DatabaseConnection) => {
    setBusyId(conn.id);
    setFeedback(null);
    try {
      const res = await apiFetch<{ ok: boolean; latency_ms?: number; error?: string }>(
        `/v1/connections/${conn.id}/test`,
        { method: "POST" }
      );
      setFeedback({
        type: res.ok ? "ok" : "err",
        msg: res.ok
          ? `Connected to ${conn.name} (${res.latency_ms} ms)`
          : `Connection failed for ${conn.name}: ${res.error}`,
      });
      await load();
    } catch (err) {
      setFeedback({ type: "err", msg: err instanceof Error ? err.message : "Test failed" });
    } finally {
      setBusyId(null);
    }
  };

  const handleToggleDisconnect = async (conn: DatabaseConnection) => {
    setBusyId(conn.id);
    setFeedback(null);
    try {
      if (conn.is_enabled) {
        await apiFetch(`/v1/connections/${conn.id}/disconnect`, { method: "POST" });
        setFeedback({ type: "ok", msg: `Disconnected ${conn.name}.` });
      } else {
        await apiFetch(`/v1/connections/${conn.id}`, {
          method: "PATCH",
          body: JSON.stringify({ is_enabled: true }),
        });
        setFeedback({ type: "ok", msg: `Re-enabled ${conn.name}.` });
      }
      await load();
    } catch (err) {
      setFeedback({ type: "err", msg: err instanceof Error ? err.message : "Action failed" });
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = async (conn: DatabaseConnection) => {
    if (!confirm(`Delete connection "${conn.name}"? This only removes it from NeonBridge and never deletes your Neon database.`)) {
      return;
    }
    setBusyId(conn.id);
    try {
      await apiFetch(`/v1/connections/${conn.id}`, { method: "DELETE" });
      setFeedback({ type: "ok", msg: `Deleted ${conn.name}.` });
      await load();
    } catch (err) {
      setFeedback({ type: "err", msg: err instanceof Error ? err.message : "Delete failed" });
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-white">Neon Database Connections</h1>
          <p className="text-sm text-slate-400">
            Manage your connected PostgreSQL databases. Credentials are encrypted at rest and never displayed.
          </p>
        </div>
        <Link href="/dashboard/connections/new" className="btn-primary">
          <PlusCircle className="h-4 w-4" /> Add Neon Connection
        </Link>
      </div>

      {feedback && (
        <div
          className={`rounded-lg border p-3 text-xs ${
            feedback.type === "ok"
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
              : "border-rose-500/30 bg-rose-500/10 text-rose-300"
          }`}
        >
          {feedback.msg}
        </div>
      )}

      <div className="card overflow-hidden">
        {loading ? (
          <div className="p-8 text-center text-sm text-slate-400">Loading connections...</div>
        ) : connections.length === 0 ? (
          <div className="p-10 text-center">
            <p className="text-sm text-slate-400">You have not connected any Neon databases yet.</p>
            <Link href="/dashboard/connections/new" className="btn-primary mt-4 inline-flex">
              Connect your first Neon DB
            </Link>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-800 bg-slate-900/50 text-xs text-slate-400">
                <tr>
                  <th className="px-4 py-3">Connection</th>
                  <th className="px-4 py-3">Role / Shard</th>
                  <th className="px-4 py-3">Endpoint</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Storage</th>
                  <th className="px-4 py-3">Last Check</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {connections.map((c) => (
                  <tr key={c.id} className="hover:bg-slate-900/40">
                    <td className="px-4 py-3">
                      <div className="font-medium text-white">{c.name}</div>
                      {c.last_error && (
                        <div className="text-[11px] text-rose-400 truncate max-w-xs" title={c.last_error}>
                          {c.last_error}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-300 capitalize">
                      {c.role}
                      {c.shard_index != null && <span className="ml-1.5 text-slate-500">#{c.shard_index}</span>}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-slate-400">
                      {c.host_display}/{c.database_name}
                    </td>
                    <td className="px-4 py-3">
                      <ConnectionStatusBadge status={c.status} />
                      {c.latency_ms != null && (
                        <div className="mt-0.5 text-[11px] text-slate-500">{c.latency_ms} ms</div>
                      )}
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-300">
                      {formatBytes(c.storage_used_bytes)} / {formatBytes(c.storage_limit_bytes)}
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-400">{formatDate(c.last_checked_at)}</td>
                    <td className="px-4 py-3">
                      <div className="flex items-center justify-end gap-1.5">
                        <button
                          onClick={() => handleTest(c)}
                          disabled={busyId === c.id}
                          className="btn-secondary px-2.5 py-1 text-xs"
                          title="Test Connection"
                        >
                          <Activity className="h-3.5 w-3.5" /> Test
                        </button>
                        <button
                          onClick={() => handleToggleDisconnect(c)}
                          disabled={busyId === c.id}
                          className="btn-secondary px-2.5 py-1 text-xs"
                          title={c.is_enabled ? "Disconnect" : "Enable"}
                        >
                          {c.is_enabled ? <Unplug className="h-3.5 w-3.5" /> : <PlugZap className="h-3.5 w-3.5" />}
                        </button>
                        <button
                          onClick={() => handleDelete(c)}
                          disabled={busyId === c.id}
                          className="btn-secondary px-2.5 py-1 text-xs text-rose-400 hover:text-rose-300"
                          title="Delete"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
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
