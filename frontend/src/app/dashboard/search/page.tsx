"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, Search } from "lucide-react";
import { apiFetch, DatabaseConnection } from "@/lib/api";

interface CatalogMatch {
  connection_id: string;
  connection_name: string;
  match_type: string;
  schema: string;
  table: string;
  column: string | null;
  detail: string;
}

export default function SearchPage() {
  const [connections, setConnections] = useState<DatabaseConnection[]>([]);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [mode, setMode] = useState<"catalog" | "records">("catalog");
  const [query, setQuery] = useState("");
  const [table, setTable] = useState("");
  const [column, setColumn] = useState("");
  const [catalogRes, setCatalogRes] = useState<{ matches: CatalogMatch[]; degraded_databases: { name: string; error: string }[]; duration_ms: number } | null>(null);
  const [recordRes, setRecordRes] = useState<{ rows: Record<string, unknown>[]; degraded_databases: { name: string; error: string }[]; duration_ms: number } | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    apiFetch<DatabaseConnection[]>("/v1/connections").then((list) => {
      const enabled = list.filter((c) => c.is_enabled);
      setConnections(enabled);
      setSelectedIds(enabled.map((c) => c.id));
    });
  }, []);

  const runSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      if (mode === "catalog") {
        const res = await apiFetch<NonNullable<typeof catalogRes>>("/v1/search/catalog", {
          method: "POST",
          body: JSON.stringify({ query, connection_ids: selectedIds }),
        });
        setCatalogRes(res);
      } else {
        const res = await apiFetch<NonNullable<typeof recordRes>>("/v1/search/records", {
          method: "POST",
          body: JSON.stringify({ table, column, query, connection_ids: selectedIds, limit: 100 }),
        });
        setRecordRes(res);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Search failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-white flex items-center gap-2">
          <Search className="h-6 w-6 text-emerald-400" /> Multi-Database Search
        </h1>
        <p className="text-sm text-slate-400">
          Search table/column catalogs or query compatible records across multiple connected Neon databases concurrently.
        </p>
      </div>

      {error && <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-300">{error}</div>}

      <form onSubmit={runSearch} className="card p-5 space-y-4">
        <div className="flex gap-2">
          <button type="button" onClick={() => setMode("catalog")} className={mode === "catalog" ? "btn-primary py-1.5 px-3 text-xs" : "btn-secondary py-1.5 px-3 text-xs"}>
            Tables & Columns
          </button>
          <button type="button" onClick={() => setMode("records")} className={mode === "records" ? "btn-primary py-1.5 px-3 text-xs" : "btn-secondary py-1.5 px-3 text-xs"}>
            Table Records
          </button>
        </div>

        <div className="grid gap-3 sm:grid-cols-4">
          {mode === "records" && (
            <>
              <input className="input" required placeholder="Table name" value={table} onChange={(e) => setTable(e.target.value)} />
              <input className="input" required placeholder="Column name" value={column} onChange={(e) => setColumn(e.target.value)} />
            </>
          )}
          <input
            className={`input ${mode === "catalog" ? "sm:col-span-3" : ""}`}
            required
            placeholder={mode === "catalog" ? "Search table or column name..." : "Search value..."}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <button type="submit" disabled={loading || selectedIds.length === 0} className="btn-primary">
            <Search className="h-4 w-4" /> {loading ? "Searching..." : "Search"}
          </button>
        </div>
        <div className="text-xs text-slate-400">Searching across {selectedIds.length} enabled database(s).</div>
      </form>

      {mode === "catalog" && catalogRes && (
        <div className="space-y-3">
          {catalogRes.degraded_databases.length > 0 && (
            <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200 flex gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              Partial results: {catalogRes.degraded_databases.map((d) => d.name).join(", ")} unavailable.
            </div>
          )}
          <div className="card overflow-hidden">
            <div className="px-4 py-2.5 border-b border-slate-800 text-xs text-slate-400">
              {catalogRes.matches.length} matches in {catalogRes.duration_ms} ms
            </div>
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-900/50 text-slate-400">
                <tr><th className="px-4 py-2">Database</th><th className="px-4 py-2">Type</th><th className="px-4 py-2">Schema.Table</th><th className="px-4 py-2">Column</th><th className="px-4 py-2">Detail</th></tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {catalogRes.matches.map((m, i) => (
                  <tr key={i}>
                    <td className="px-4 py-2 text-emerald-300">{m.connection_name}</td>
                    <td className="px-4 py-2 capitalize text-slate-300">{m.match_type}</td>
                    <td className="px-4 py-2 font-mono text-white">{m.schema}.{m.table}</td>
                    <td className="px-4 py-2 font-mono text-sky-300">{m.column || "—"}</td>
                    <td className="px-4 py-2 text-slate-400">{m.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {mode === "records" && recordRes && (
        <div className="space-y-3">
          {recordRes.degraded_databases.length > 0 && (
            <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200 flex gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              Partial results: {recordRes.degraded_databases.map((d) => d.name).join(", ")} unavailable.
            </div>
          )}
          <div className="card p-4 overflow-x-auto">
            <div className="text-xs text-slate-400 mb-3">{recordRes.rows.length} rows merged in {recordRes.duration_ms} ms</div>
            <pre className="text-xs font-mono text-emerald-200 max-h-96 overflow-auto">
              {JSON.stringify(recordRes.rows, null, 2)}
            </pre>
          </div>
        </div>
      )}
    </div>
  );
}
