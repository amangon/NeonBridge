"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, BookmarkPlus, Download, Play, Square, TerminalSquare, Trash2 } from "lucide-react";
import { apiFetch, API_URL, DatabaseConnection, getStoredToken } from "@/lib/api";

interface PerDbResult {
  connection_id: string;
  name: string;
  status: string;
  columns: string[];
  rows: Record<string, unknown>[];
  rows_returned: number;
  duration_ms: number;
  error: string | null;
}

interface SqlResult {
  execution_id: string;
  status: string;
  duration_ms: number;
  databases_queried: number;
  databases_succeeded: number;
  databases_failed: number;
  schema_mismatch: boolean;
  columns: string[];
  unified_rows: Record<string, unknown>[];
  total_rows: number;
  per_database_results: PerDbResult[];
  degraded_databases: { connection_id: string; name: string; error: string }[];
}

interface SavedQuery {
  id: string;
  name: string;
  description: string;
  sql: string;
  target_connection_ids: string;
  read_only: boolean;
}

export default function SqlWorkspacePage() {
  const [connections, setConnections] = useState<DatabaseConnection[]>([]);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [sql, setSql] = useState("SELECT table_name, table_type\nFROM information_schema.tables\nWHERE table_schema = 'public'\nLIMIT 25;");
  const [readOnly, setReadOnly] = useState(true);
  const [maxRows, setMaxRows] = useState(200);
  const [running, setRunning] = useState(false);
  const [activeExecId, setActiveExecId] = useState<string | null>(null);
  const [result, setResult] = useState<SqlResult | null>(null);
  const [saved, setSaved] = useState<SavedQuery[]>([]);
  const [saveName, setSaveName] = useState("");
  const [error, setError] = useState("");

  const loadMeta = () => {
    apiFetch<DatabaseConnection[]>("/v1/connections").then((list) => {
      const enabled = list.filter((c) => c.is_enabled);
      setConnections(enabled);
      setSelectedIds((prev) => (prev.length === 0 ? enabled.slice(0, 5).map((c) => c.id) : prev));
    });
    apiFetch<SavedQuery[]>("/v1/sql/saved").then(setSaved);
  };

  useEffect(() => {
    loadMeta();
  }, []);

  const toggleDb = (id: string) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const runQuery = async () => {
    if (selectedIds.length === 0) {
      setError("Select at least one database.");
      return;
    }
    const execId =
      typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? crypto.randomUUID()
        : `exec-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
    setActiveExecId(execId);
    setRunning(true);
    setError("");
    try {
      const res = await apiFetch<SqlResult>("/v1/sql/execute", {
        method: "POST",
        body: JSON.stringify({
          sql,
          connection_ids: selectedIds,
          read_only: readOnly,
          max_rows: Number(maxRows),
          execution_id: execId,
        }),
      });
      setResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Query execution failed");
    } finally {
      setRunning(false);
      setActiveExecId(null);
    }
  };

  const stopQuery = async () => {
    if (!activeExecId) return;
    await apiFetch(`/v1/sql/cancel/${activeExecId}`, { method: "POST" });
  };

  const saveQuery = async () => {
    if (!saveName.trim()) return;
    await apiFetch("/v1/sql/saved", {
      method: "POST",
      body: JSON.stringify({
        name: saveName,
        sql,
        target_connection_ids: selectedIds,
        read_only: readOnly,
      }),
    });
    setSaveName("");
    loadMeta();
  };

  const exportRows = async (format: "csv" | "json") => {
    if (!result || result.unified_rows.length === 0) return;
    const token = getStoredToken();
    const res = await fetch(`${API_URL}/v1/sql/export`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({
        rows: result.unified_rows,
        columns: [...result.columns, "_source_db_name", "_source_db_id"],
        format,
        filename: "merged_results",
      }),
    });
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `merged_results.${format}`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-white flex items-center gap-2">
            <TerminalSquare className="h-6 w-6 text-emerald-400" /> Unified SQL Workspace
          </h1>
          <p className="text-sm text-slate-400">
            Execute SQL against one or multiple Neon databases and merge matching result sets automatically.
          </p>
        </div>
      </div>

      {error && <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-300">{error}</div>}

      <div className="grid gap-5 lg:grid-cols-4">
        <div className="space-y-4">
          <div className="card p-4 space-y-2.5 max-h-72 overflow-y-auto">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">Target DBs ({selectedIds.length})</span>
              <button
                onClick={() => setSelectedIds(selectedIds.length === connections.length ? [] : connections.map((c) => c.id))}
                className="text-[11px] text-emerald-400 cursor-pointer"
              >
                {selectedIds.length === connections.length ? "Clear" : "All"}
              </button>
            </div>
            {connections.length === 0 ? (
              <p className="text-xs text-slate-500">No enabled databases connected.</p>
            ) : (
              connections.map((c) => (
                <label key={c.id} className="flex items-center gap-2 text-xs text-slate-200 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={selectedIds.includes(c.id)}
                    onChange={() => toggleDb(c.id)}
                    className="accent-emerald-500"
                  />
                  <span className="truncate">{c.name}</span>
                </label>
              ))
            )}
          </div>

          <div className="card p-4 space-y-3">
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">Saved Queries</div>
            <div className="flex gap-2">
              <input className="input py-1.5 text-xs" placeholder="Query name" value={saveName} onChange={(e) => setSaveName(e.target.value)} />
              <button onClick={saveQuery} className="btn-secondary px-2.5 py-1.5 text-xs" title="Save Query">
                <BookmarkPlus className="h-3.5 w-3.5" />
              </button>
            </div>
            <div className="space-y-1.5 max-h-56 overflow-y-auto">
              {saved.map((q) => (
                <div key={q.id} className="flex items-center justify-between rounded bg-slate-900/70 px-2.5 py-1.5 text-xs">
                  <button
                    onClick={() => {
                      setSql(q.sql);
                      setReadOnly(q.read_only);
                    }}
                    className="text-left text-slate-200 hover:text-emerald-300 truncate cursor-pointer"
                  >
                    {q.name}
                  </button>
                  <button
                    onClick={async () => {
                      await apiFetch(`/v1/sql/saved/${q.id}`, { method: "DELETE" });
                      loadMeta();
                    }}
                    className="text-slate-500 hover:text-rose-400 ml-2 cursor-pointer"
                  >
                    <Trash2 className="h-3 w-3" />
                  </button>
                </div>
              ))}
            </div>
          </div>
        </div>

        <div className="lg:col-span-3 space-y-4 min-w-0">
          <div className="card overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 px-4 py-2.5">
              <div className="flex items-center gap-4 text-xs">
                <label className="inline-flex items-center gap-1.5 text-slate-200 cursor-pointer">
                  <input type="checkbox" checked={readOnly} onChange={(e) => setReadOnly(e.target.checked)} className="accent-emerald-500" />
                  Read-only safe mode
                </label>
                <label className="inline-flex items-center gap-1.5 text-slate-400">
                  Max rows/DB:
                  <input
                    type="number"
                    min={1}
                    max={1000}
                    value={maxRows}
                    onChange={(e) => setMaxRows(Number(e.target.value))}
                    className="input w-20 py-1 text-xs"
                  />
                </label>
              </div>
              <div className="flex items-center gap-2">
                {running ? (
                  <button onClick={stopQuery} className="btn-secondary text-rose-400 border-rose-500/30 py-1.5 px-3 text-xs">
                    <Square className="h-3.5 w-3.5" /> Stop
                  </button>
                ) : (
                  <button onClick={runQuery} className="btn-primary py-1.5 px-4 text-xs">
                    <Play className="h-3.5 w-3.5" /> Run Query
                  </button>
                )}
              </div>
            </div>
            <textarea
              className="w-full h-44 bg-slate-950 p-4 font-mono text-sm text-emerald-200 outline-none resize-y"
              value={sql}
              onChange={(e) => setSql(e.target.value)}
              spellCheck={false}
            />
          </div>

          {result && (
            <div className="space-y-4">
              <div className="card px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs">
                <div className="flex flex-wrap items-center gap-4">
                  <span className={`font-semibold uppercase ${result.status === "success" ? "text-emerald-400" : result.status === "partial_failure" ? "text-amber-400" : "text-rose-400"}`}>
                    {result.status}
                  </span>
                  <span className="text-slate-300">Rows: <strong className="text-white">{result.total_rows}</strong></span>
                  <span className="text-slate-300">DBs OK: <strong className="text-emerald-300">{result.databases_succeeded}/{result.databases_queried}</strong></span>
                  <span className="text-slate-300">Duration: <strong className="text-white">{result.duration_ms} ms</strong></span>
                </div>
                {!result.schema_mismatch && result.unified_rows.length > 0 && (
                  <div className="flex gap-2">
                    <button onClick={() => exportRows("csv")} className="btn-secondary px-2.5 py-1 text-xs"><Download className="h-3.5 w-3.5" /> CSV</button>
                    <button onClick={() => exportRows("json")} className="btn-secondary px-2.5 py-1 text-xs"><Download className="h-3.5 w-3.5" /> JSON</button>
                  </div>
                )}
              </div>

              {result.schema_mismatch && (
                <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200 flex gap-2">
                  <AlertTriangle className="h-4 w-4 shrink-0" />
                  Schema mismatch detected across databases. Results are displayed separately below so no columns are silently dropped.
                </div>
              )}

              {result.degraded_databases.length > 0 && (
                <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
                  <strong>Partial failure:</strong> {result.degraded_databases.map((d) => `${d.name} (${d.error})`).join(" • ")}
                </div>
              )}

              {!result.schema_mismatch && result.unified_rows.length > 0 && (
                <div className="card overflow-hidden">
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-900 border-b border-slate-800 text-slate-300">
                        <tr>
                          <th className="px-3 py-2">Source DB</th>
                          {result.columns.map((c) => <th key={c} className="px-3 py-2">{c}</th>)}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/70">
                        {result.unified_rows.map((r, i) => (
                          <tr key={i}>
                            <td className="px-3 py-2 text-emerald-300 whitespace-nowrap">{String(r._source_db_name)}</td>
                            {result.columns.map((c) => (
                              <td key={c} className="px-3 py-2 font-mono text-slate-300 max-w-xs truncate">
                                {r[c] === null ? <span className="text-slate-600 italic">NULL</span> : String(r[c])}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              <div className="card p-4 space-y-2">
                <div className="text-xs font-semibold text-slate-400 uppercase tracking-wider">Per-Database Execution Summary</div>
                {result.per_database_results.map((r) => (
                  <div key={r.connection_id} className="flex flex-wrap items-center justify-between gap-2 rounded bg-slate-900/60 border border-slate-800 px-3 py-2 text-xs">
                    <span className="font-medium text-white">{r.name}</span>
                    <div className="flex items-center gap-4">
                      <span className={r.status === "success" ? "text-emerald-400" : "text-rose-400"}>{r.status}</span>
                      <span className="text-slate-400">{r.rows_returned} rows</span>
                      <span className="text-slate-400">{r.duration_ms} ms</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
