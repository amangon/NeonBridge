"use client";

import { useEffect, useState } from "react";
import { Download, Eye, EyeOff, FolderTree, RefreshCw, Search, Table2 } from "lucide-react";
import { apiFetch, API_URL, DatabaseConnection, formatBytes, getStoredToken } from "@/lib/api";

interface DbObject {
  schema: string;
  name: string;
  type: string;
  row_estimate: number;
}

interface DbInfo {
  connection_id: string;
  connection_name: string;
  database_name: string;
  pg_version: string;
  storage_used_bytes: number;
  schemas: string[];
  objects: DbObject[];
  latency_ms: number;
}

interface TableStructure {
  schema: string;
  table: string;
  row_estimate: number;
  columns: { name: string; data_type: string; is_nullable: boolean; default: string | null; is_primary_key: boolean }[];
  primary_keys: string[];
  foreign_keys: { constraint_name: string; column: string; references: string }[];
  indexes: { name: string; definition: string }[];
  constraints: { name: string; type: string; column: string | null }[];
}

interface TableRows {
  columns: string[];
  rows: Record<string, unknown>[];
  count: number;
  limit: number;
  offset: number;
  latency_ms: number;
}

export default function ExplorerPage() {
  const [connections, setConnections] = useState<DatabaseConnection[]>([]);
  const [selectedDbId, setSelectedDbId] = useState("");
  const [dbInfo, setDbInfo] = useState<DbInfo | null>(null);
  const [selectedObj, setSelectedObj] = useState<DbObject | null>(null);
  const [structure, setStructure] = useState<TableStructure | null>(null);
  const [rowsData, setRowsData] = useState<TableRows | null>(null);
  const [tab, setTab] = useState<"data" | "columns" | "indexes" | "constraints">("data");
  const [limit] = useState(50);
  const [offset, setOffset] = useState(0);
  const [sortBy, setSortBy] = useState("");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");
  const [searchCol, setSearchCol] = useState("");
  const [searchTerm, setSearchTerm] = useState("");
  const [hiddenCols, setHiddenCols] = useState<string[]>([]);
  const [jsonInspect, setJsonInspect] = useState<{ col: string; value: unknown } | null>(null);
  const [loadingInfo, setLoadingInfo] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    apiFetch<DatabaseConnection[]>("/v1/connections").then((list) => {
      const enabled = list.filter((c) => c.is_enabled);
      setConnections(enabled);
      if (enabled.length > 0) setSelectedDbId(enabled[0].id);
    });
  }, []);

  useEffect(() => {
    if (!selectedDbId) return;
    setLoadingInfo(true);
    setError("");
    setSelectedObj(null);
    setStructure(null);
    setRowsData(null);
    apiFetch<DbInfo>(`/v1/explorer/${selectedDbId}/info`)
      .then((info) => {
        setDbInfo(info);
        if (info.objects.length > 0) setSelectedObj(info.objects[0]);
      })
      .catch((err) => {
        setDbInfo(null);
        setError(err instanceof Error ? err.message : "Failed to inspect database");
      })
      .finally(() => setLoadingInfo(false));
  }, [selectedDbId]);

  const loadTable = async (obj: DbObject, nextOffset = 0) => {
    if (!selectedDbId) return;
    setError("");
    try {
      const [st, rw] = await Promise.all([
        apiFetch<TableStructure>(`/v1/explorer/${selectedDbId}/schemas/${obj.schema}/tables/${obj.name}/structure`),
        apiFetch<TableRows>(
          `/v1/explorer/${selectedDbId}/schemas/${obj.schema}/tables/${obj.name}/rows?limit=${limit}&offset=${nextOffset}` +
            (sortBy ? `&sort_by=${encodeURIComponent(sortBy)}&sort_dir=${sortDir}` : "") +
            (searchCol && searchTerm ? `&search_column=${encodeURIComponent(searchCol)}&search_term=${encodeURIComponent(searchTerm)}` : "")
        ),
      ]);
      setStructure(st);
      setRowsData(rw);
      setOffset(nextOffset);
      if (!searchCol && st.columns.length > 0) setSearchCol(st.columns[0].name);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load table");
    }
  };

  useEffect(() => {
    if (selectedObj) loadTable(selectedObj, 0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedObj, sortBy, sortDir]);

  const exportFile = async (format: "csv" | "json") => {
    if (!selectedDbId || !selectedObj) return;
    const token = getStoredToken();
    const res = await fetch(
      `${API_URL}/v1/explorer/${selectedDbId}/schemas/${selectedObj.schema}/tables/${selectedObj.name}/export?format=${format}&limit=500`,
      { headers: token ? { Authorization: `Bearer ${token}` } : {} }
    );
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${selectedObj.name}.${format}`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const toggleCol = (col: string) => {
    setHiddenCols((prev) => (prev.includes(col) ? prev.filter((c) => c !== col) : [...prev, col]));
  };

  const visibleCols = (rowsData?.columns || []).filter((c) => !hiddenCols.includes(c));

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-white flex items-center gap-2">
            <FolderTree className="h-6 w-6 text-emerald-400" /> Database Explorer
          </h1>
          <p className="text-sm text-slate-400">Browse schemas, tables, columns, indexes, constraints, and paginated records.</p>
        </div>
        <select className="input w-72" value={selectedDbId} onChange={(e) => setSelectedDbId(e.target.value)}>
          {connections.length === 0 && <option value="">No enabled databases</option>}
          {connections.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name} ({c.database_name})
            </option>
          ))}
        </select>
      </div>

      {error && <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-300">{error}</div>}

      {dbInfo && (
        <div className="card px-4 py-3 flex flex-wrap items-center gap-5 text-xs text-slate-300">
          <span>DB: <strong className="text-white">{dbInfo.database_name}</strong></span>
          <span>Engine: <strong className="text-white">{dbInfo.pg_version || "PostgreSQL"}</strong></span>
          <span>Size: <strong className="text-white">{formatBytes(dbInfo.storage_used_bytes)}</strong></span>
          <span>Schemas: <strong className="text-white">{dbInfo.schemas.length}</strong></span>
          <span>Objects: <strong className="text-white">{dbInfo.objects.length}</strong></span>
          <span>Latency: <strong className="text-emerald-400">{dbInfo.latency_ms} ms</strong></span>
        </div>
      )}

      <div className="grid gap-5 lg:grid-cols-4">
        <div className="card p-3 space-y-1 max-h-[640px] overflow-y-auto">
          <div className="px-2 py-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Tables & Views
          </div>
          {loadingInfo ? (
            <div className="p-4 text-xs text-slate-500">Inspecting database...</div>
          ) : !dbInfo || dbInfo.objects.length === 0 ? (
            <div className="p-4 text-xs text-slate-500">No tables found.</div>
          ) : (
            dbInfo.objects.map((o) => {
              const active = selectedObj?.schema === o.schema && selectedObj?.name === o.name;
              return (
                <button
                  key={`${o.schema}.${o.name}`}
                  onClick={() => {
                    setSelectedObj(o);
                    setHiddenCols([]);
                  }}
                  className={`w-full flex items-center justify-between rounded-lg px-2.5 py-2 text-left text-xs transition cursor-pointer ${
                    active ? "bg-emerald-500/15 text-emerald-300 border border-emerald-500/30" : "text-slate-300 hover:bg-slate-900"
                  }`}
                >
                  <span className="flex items-center gap-2 truncate">
                    <Table2 className="h-3.5 w-3.5 shrink-0" />
                    <span className="truncate">{o.schema}.{o.name}</span>
                  </span>
                  <span className="text-[10px] text-slate-500 ml-2">~{o.row_estimate}</span>
                </button>
              );
            })
          )}
        </div>

        <div className="lg:col-span-3 space-y-4 min-w-0">
          {selectedObj && (
            <div className="card overflow-hidden">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 px-4 py-3">
                <div className="flex items-center gap-2">
                  {(["data", "columns", "indexes", "constraints"] as const).map((t) => (
                    <button
                      key={t}
                      onClick={() => setTab(t)}
                      className={`rounded-md px-3 py-1 text-xs font-medium capitalize cursor-pointer ${
                        tab === t ? "bg-emerald-500/20 text-emerald-300" : "text-slate-400 hover:text-white"
                      }`}
                    >
                      {t}
                    </button>
                  ))}
                </div>
                <div className="flex items-center gap-2">
                  <button onClick={() => exportFile("csv")} className="btn-secondary px-2.5 py-1 text-xs">
                    <Download className="h-3.5 w-3.5" /> CSV
                  </button>
                  <button onClick={() => exportFile("json")} className="btn-secondary px-2.5 py-1 text-xs">
                    <Download className="h-3.5 w-3.5" /> JSON
                  </button>
                  <button onClick={() => loadTable(selectedObj, offset)} className="btn-secondary px-2.5 py-1 text-xs">
                    <RefreshCw className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>

              {tab === "data" && rowsData && (
                <div className="p-4 space-y-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <select className="input w-40 py-1.5 text-xs" value={searchCol} onChange={(e) => setSearchCol(e.target.value)}>
                      {rowsData.columns.map((c) => <option key={c} value={c}>{c}</option>)}
                    </select>
                    <input
                      className="input w-56 py-1.5 text-xs"
                      placeholder="Filter value..."
                      value={searchTerm}
                      onChange={(e) => setSearchTerm(e.target.value)}
                    />
                    <button onClick={() => loadTable(selectedObj, 0)} className="btn-primary py-1.5 px-3 text-xs">
                      <Search className="h-3.5 w-3.5" /> Apply
                    </button>
                    <div className="flex flex-wrap gap-1 ml-auto">
                      {rowsData.columns.slice(0, 8).map((col) => {
                        const hidden = hiddenCols.includes(col);
                        return (
                          <button
                            key={col}
                            onClick={() => toggleCol(col)}
                            className={`inline-flex items-center gap-1 rounded px-2 py-0.5 text-[10px] border cursor-pointer ${
                              hidden ? "border-slate-700 text-slate-500" : "border-emerald-500/30 text-emerald-300 bg-emerald-500/10"
                            }`}
                          >
                            {hidden ? <EyeOff className="h-2.5 w-2.5" /> : <Eye className="h-2.5 w-2.5" />}
                            {col}
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  <div className="overflow-x-auto border border-slate-800 rounded-lg">
                    <table className="w-full text-left text-xs">
                      <thead className="bg-slate-900 text-slate-300 border-b border-slate-800">
                        <tr>
                          {visibleCols.map((col) => (
                            <th
                              key={col}
                              onClick={() => {
                                if (sortBy === col) setSortDir((d) => (d === "asc" ? "desc" : "asc"));
                                else { setSortBy(col); setSortDir("asc"); }
                              }}
                              className="px-3 py-2 font-medium cursor-pointer hover:text-emerald-300 whitespace-nowrap"
                            >
                              {col} {sortBy === col ? (sortDir === "asc" ? "↑" : "↓") : ""}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/70">
                        {rowsData.rows.length === 0 ? (
                          <tr><td colSpan={visibleCols.length || 1} className="px-3 py-6 text-center text-slate-500">No rows returned.</td></tr>
                        ) : (
                          rowsData.rows.map((r, i) => (
                            <tr key={i} className="hover:bg-slate-900/40">
                              {visibleCols.map((col) => {
                                const val = r[col];
                                const isObj = val !== null && typeof val === "object";
                                return (
                                  <td key={col} className="px-3 py-2 font-mono text-slate-300 max-w-xs truncate">
                                    {val === null ? (
                                      <span className="text-slate-600 italic">NULL</span>
                                    ) : isObj ? (
                                      <button
                                        onClick={() => setJsonInspect({ col, value: val })}
                                        className="text-sky-400 underline cursor-pointer"
                                      >
                                        {JSON.stringify(val).slice(0, 48)}
                                      </button>
                                    ) : (
                                      String(val)
                                    )}
                                  </td>
                                );
                              })}
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>

                  <div className="flex items-center justify-between text-xs text-slate-400">
                    <span>Showing {offset + 1}–{offset + rowsData.count} ({rowsData.latency_ms} ms)</span>
                    <div className="flex gap-2">
                      <button
                        disabled={offset === 0}
                        onClick={() => loadTable(selectedObj, Math.max(0, offset - limit))}
                        className="btn-secondary px-3 py-1 text-xs disabled:opacity-40"
                      >
                        Prev
                      </button>
                      <button
                        disabled={rowsData.count < limit}
                        onClick={() => loadTable(selectedObj, offset + limit)}
                        className="btn-secondary px-3 py-1 text-xs disabled:opacity-40"
                      >
                        Next
                      </button>
                    </div>
                  </div>
                </div>
              )}

              {tab === "columns" && structure && (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-900/60 text-slate-400 border-b border-slate-800">
                      <tr><th className="px-4 py-2.5">Column</th><th className="px-4 py-2.5">Type</th><th className="px-4 py-2.5">Nullable</th><th className="px-4 py-2.5">Default</th><th className="px-4 py-2.5">Key</th></tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/70">
                      {structure.columns.map((c) => (
                        <tr key={c.name}>
                          <td className="px-4 py-2.5 font-mono text-white">{c.name}</td>
                          <td className="px-4 py-2.5 text-sky-300">{c.data_type}</td>
                          <td className="px-4 py-2.5 text-slate-400">{c.is_nullable ? "YES" : "NO"}</td>
                          <td className="px-4 py-2.5 font-mono text-slate-500">{c.default || "—"}</td>
                          <td className="px-4 py-2.5">{c.is_primary_key && <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-amber-300">PK</span>}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {tab === "indexes" && structure && (
                <div className="p-4 space-y-2">
                  {structure.indexes.length === 0 ? <p className="text-xs text-slate-500">No indexes.</p> : structure.indexes.map((idx) => (
                    <div key={idx.name} className="rounded-lg bg-slate-900/60 border border-slate-800 p-3">
                      <div className="text-xs font-semibold text-emerald-300">{idx.name}</div>
                      <div className="mt-1 font-mono text-[11px] text-slate-400 break-all">{idx.definition}</div>
                    </div>
                  ))}
                </div>
              )}

              {tab === "constraints" && structure && (
                <div className="p-4 space-y-2">
                  {structure.constraints.map((c, i) => (
                    <div key={i} className="flex items-center justify-between rounded-lg bg-slate-900/60 border border-slate-800 px-3 py-2 text-xs">
                      <span className="font-mono text-white">{c.name}</span>
                      <span className="text-slate-400">{c.type} {c.column ? `(${c.column})` : ""}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {jsonInspect && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" onClick={() => setJsonInspect(null)}>
          <div className="card max-w-2xl w-full p-5 space-y-3" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between">
              <div className="text-sm font-semibold text-white">JSON Inspector: {jsonInspect.col}</div>
              <button onClick={() => setJsonInspect(null)} className="text-xs text-slate-400 hover:text-white cursor-pointer">Close</button>
            </div>
            <pre className="max-h-96 overflow-auto rounded-lg bg-slate-950 border border-slate-800 p-4 text-xs text-emerald-300 font-mono">
              {JSON.stringify(jsonInspect.value, null, 2)}
            </pre>
          </div>
        </div>
      )}
    </div>
  );
}
