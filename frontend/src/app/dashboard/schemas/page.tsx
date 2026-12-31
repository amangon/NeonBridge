"use client";

import { useEffect, useState } from "react";
import { Layers, Play, PlusCircle, Trash2 } from "lucide-react";
import { apiFetch } from "@/lib/api";

const PG_TYPES = ["TEXT", "VARCHAR(255)", "INTEGER", "BIGINT", "NUMERIC(12,2)", "BOOLEAN", "UUID", "JSONB", "TIMESTAMPTZ", "DATE"];

interface ColDef {
  name: string;
  type: string;
  nullable: boolean;
}

interface LogicalTableItem {
  id: string;
  table_name: string;
  description: string;
  primary_key_column: string;
  shard_key_column: string;
  columns: ColDef[];
  version: number;
  ddl: string;
}

export default function SchemasPage() {
  const [tables, setTables] = useState<LogicalTableItem[]>([]);
  const [tableName, setTableName] = useState("");
  const [pkCol, setPkCol] = useState("id");
  const [shardKey, setShardKey] = useState("org_id");
  const [cols, setCols] = useState<ColDef[]>([
    { name: "id", type: "TEXT", nullable: false },
    { name: "org_id", type: "TEXT", nullable: false },
    { name: "name", type: "TEXT", nullable: true },
  ]);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const load = () => {
    apiFetch<LogicalTableItem[]>("/v1/schemas").then(setTables);
  };

  useEffect(() => {
    load();
  }, []);

  const addCol = () => setCols((prev) => [...prev, { name: "", type: "TEXT", nullable: true }]);

  const createTable = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      await apiFetch("/v1/schemas", {
        method: "POST",
        body: JSON.stringify({
          table_name: tableName,
          primary_key_column: pkCol,
          shard_key_column: shardKey,
          columns: cols.filter((c) => c.name.trim()),
        }),
      });
      setTableName("");
      setMsg("Logical table created.");
      load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to create logical table");
    }
  };

  const applyToShards = async (name: string) => {
    setErr("");
    setMsg("");
    try {
      const res = await apiFetch<{ applied: number; failed: number }>(`/v1/schemas/${name}/apply`, { method: "POST" });
      setMsg(`Synced '${name}' DDL: ${res.applied} shard(s) applied, ${res.failed} failed.`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Apply failed");
    }
  };

  const remove = async (name: string) => {
    if (!confirm(`Remove logical schema '${name}' from registry? (Does not drop tables from Neon DBs.)`)) return;
    await apiFetch(`/v1/schemas/${name}`, { method: "DELETE" });
    load();
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-white flex items-center gap-2">
          <Layers className="h-6 w-6 text-emerald-400" /> Unified Logical Tables
        </h1>
        <p className="text-sm text-slate-400">
          Define logical tables once with a shard key and synchronize identical DDL across every connected Neon node.
        </p>
      </div>

      {err && <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-300">{err}</div>}
      {msg && <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-300">{msg}</div>}

      <form onSubmit={createTable} className="card p-5 space-y-4">
        <div className="text-sm font-semibold text-white">Define New Logical Table</div>
        <div className="grid gap-3 sm:grid-cols-3">
          <input className="input text-xs" required placeholder="table_name (e.g. invoices)" value={tableName} onChange={(e) => setTableName(e.target.value)} />
          <input className="input text-xs" required placeholder="Primary key (e.g. id)" value={pkCol} onChange={(e) => setPkCol(e.target.value)} />
          <input className="input text-xs" required placeholder="Shard key (e.g. org_id)" value={shardKey} onChange={(e) => setShardKey(e.target.value)} />
        </div>

        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs text-slate-400">Columns</span>
            <button type="button" onClick={addCol} className="text-xs text-emerald-400 hover:text-emerald-300 cursor-pointer">+ Add column</button>
          </div>
          {cols.map((col, idx) => (
            <div key={idx} className="grid gap-2 sm:grid-cols-4 items-center">
              <input
                className="input py-1.5 text-xs"
                placeholder="column_name"
                value={col.name}
                onChange={(e) => setCols((prev) => prev.map((x, i) => (i === idx ? { ...x, name: e.target.value } : x)))}
              />
              <select
                className="input py-1.5 text-xs"
                value={col.type}
                onChange={(e) => setCols((prev) => prev.map((x, i) => (i === idx ? { ...x, type: e.target.value } : x)))}
              >
                {PG_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
              </select>
              <label className="inline-flex items-center gap-1.5 text-xs text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={col.nullable}
                  onChange={(e) => setCols((prev) => prev.map((x, i) => (i === idx ? { ...x, nullable: e.target.checked } : x)))}
                  className="accent-emerald-500"
                />
                Nullable
              </label>
              <button
                type="button"
                onClick={() => setCols((prev) => prev.filter((_, i) => i !== idx))}
                className="text-xs text-rose-400 justify-self-end cursor-pointer"
              >
                Remove
              </button>
            </div>
          ))}
        </div>

        <button type="submit" className="btn-primary text-xs">
          <PlusCircle className="h-4 w-4" /> Register Logical Table
        </button>
      </form>

      <div className="space-y-4">
        {tables.map((t) => (
          <div key={t.id} className="card p-5 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <div className="text-base font-semibold text-white">
                  {t.table_name} <span className="ml-2 text-xs font-normal text-slate-400">v{t.version}</span>
                </div>
                <div className="text-xs text-slate-400">
                  PK: <code className="text-emerald-300">{t.primary_key_column}</code> • Shard Key:{" "}
                  <code className="text-sky-300">{t.shard_key_column}</code>
                </div>
              </div>
              <div className="flex gap-2">
                <button onClick={() => applyToShards(t.table_name)} className="btn-secondary text-xs">
                  <Play className="h-3.5 w-3.5" /> Apply to Shards
                </button>
                <button onClick={() => remove(t.table_name)} className="btn-secondary text-xs text-rose-400">
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
            <pre className="overflow-x-auto rounded-lg bg-slate-950 border border-slate-800 p-3 text-xs font-mono text-emerald-300">
              {t.ddl}
            </pre>
          </div>
        ))}
      </div>
    </div>
  );
}
