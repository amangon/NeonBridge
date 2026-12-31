"use client";

import { useEffect, useState } from "react";
import { PlusCircle, Trash2 } from "lucide-react";
import { API_URL, apiFetch, DatabaseConnection } from "@/lib/api";
import { useAuth } from "@/lib/auth";

interface RoutingRule {
  id: string;
  connection_id: string;
  table_name: string;
  partition_value: string;
  priority: number;
}

export default function ApiSettingsPage() {
  const { user, refreshUser } = useAuth();
  const [strategy, setStrategy] = useState(user?.routing_strategy || "hash");
  const [defaultConn, setDefaultConn] = useState(user?.default_connection_id || "");
  const [connections, setConnections] = useState<DatabaseConnection[]>([]);
  const [rules, setRules] = useState<RoutingRule[]>([]);
  const [tableName, setTableName] = useState("");
  const [partVal, setPartVal] = useState("*");
  const [targetId, setTargetId] = useState("");
  const [msg, setMsg] = useState("");

  const load = () => {
    Promise.all([
      apiFetch<DatabaseConnection[]>("/v1/connections"),
      apiFetch<RoutingRule[]>("/v1/connections/routing/rules"),
    ]).then(([c, r]) => {
      setConnections(c);
      setRules(r);
      if (c.length > 0 && !targetId) setTargetId(c[0].id);
    });
  };

  useEffect(() => {
    load();
  }, []);

  const saveRouting = async () => {
    await apiFetch("/v1/auth/me", {
      method: "PATCH",
      body: JSON.stringify({ routing_strategy: strategy, default_connection_id: defaultConn }),
    });
    await refreshUser();
    setMsg("Routing configuration updated.");
  };

  const addRule = async (e: React.FormEvent) => {
    e.preventDefault();
    await apiFetch("/v1/connections/routing/rules", {
      method: "POST",
      body: JSON.stringify({ table_name: tableName, partition_value: partVal, connection_id: targetId }),
    });
    setTableName("");
    setPartVal("*");
    load();
  };

  const delRule = async (id: string) => {
    await apiFetch(`/v1/connections/routing/rules/${id}`, { method: "DELETE" });
    load();
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-white">Unified API Settings</h1>
        <p className="text-sm text-slate-400">Configure how the gateway routes requests across your connected Neon databases.</p>
      </div>

      {msg && <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-300">{msg}</div>}

      <div className="card p-6 space-y-4">
        <div className="text-xs font-medium uppercase tracking-wider text-slate-400">Your Unified Endpoint</div>
        <div className="rounded-lg bg-slate-900 border border-slate-800 px-4 py-3 font-mono text-sm text-emerald-300">
          {API_URL}/v1
        </div>
        <div className="grid gap-4 sm:grid-cols-2 pt-2">
          <div>
            <label className="block text-xs text-slate-400 mb-1.5">Default Routing Strategy</label>
            <select className="input" value={strategy} onChange={(e) => setStrategy(e.target.value)}>
              <option value="hash">Deterministic Hash Partitioning</option>
              <option value="explicit">Explicit Default Database</option>
              <option value="round_robin">Round Robin</option>
            </select>
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1.5">Default Database (for explicit strategy)</label>
            <select className="input" value={defaultConn} onChange={(e) => setDefaultConn(e.target.value)}>
              <option value="">None (auto-select)</option>
              {connections.map((c) => (
                <option key={c.id} value={c.id}>{c.name}</option>
              ))}
            </select>
          </div>
        </div>
        <button onClick={saveRouting} className="btn-primary">Save Routing Settings</button>
      </div>

      <div className="card p-6 space-y-4">
        <h2 className="text-sm font-semibold text-white">Explicit Table / Partition Rules</h2>
        <form onSubmit={addRule} className="grid gap-3 sm:grid-cols-4">
          <input className="input" required placeholder="table_name" value={tableName} onChange={(e) => setTableName(e.target.value)} />
          <input className="input" required placeholder="partition_value or *" value={partVal} onChange={(e) => setPartVal(e.target.value)} />
          <select className="input" required value={targetId} onChange={(e) => setTargetId(e.target.value)}>
            {connections.map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </select>
          <button type="submit" disabled={connections.length === 0} className="btn-primary">
            <PlusCircle className="h-4 w-4" /> Add Rule
          </button>
        </form>

        <div className="divide-y divide-slate-800 pt-2">
          {rules.length === 0 ? (
            <div className="text-xs text-slate-500 py-3">No explicit rules configured. Hash partitioning handles routing automatically.</div>
          ) : (
            rules.map((r) => (
              <div key={r.id} className="flex items-center justify-between py-2.5 text-sm">
                <div className="font-mono text-xs text-slate-200">
                  {r.table_name} [partition={r.partition_value}] →{" "}
                  <span className="text-emerald-300">{connections.find((c) => c.id === r.connection_id)?.name || r.connection_id}</span>
                </div>
                <button onClick={() => delRule(r.id)} className="text-rose-400 hover:text-rose-300 cursor-pointer">
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
