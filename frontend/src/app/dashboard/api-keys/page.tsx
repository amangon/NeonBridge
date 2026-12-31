"use client";

import { useEffect, useState } from "react";
import { Ban, Copy, KeyRound, PlusCircle, RefreshCw } from "lucide-react";
import { apiFetch, ApiKeyItem, ApiKeySecret, formatDate } from "@/lib/api";

const ALL_SCOPES = ["read", "write", "delete", "query"];

export default function ApiKeysPage() {
  const [keys, setKeys] = useState<ApiKeyItem[]>([]);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [expiresInDays, setExpiresInDays] = useState("");
  const [scopes, setScopes] = useState<string[]>(["read", "write", "delete", "query"]);
  const [rateLimit, setRateLimit] = useState(120);
  const [revealed, setRevealed] = useState<ApiKeySecret | null>(null);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);

  const load = () => {
    apiFetch<ApiKeyItem[]>("/v1/api-keys")
      .then(setKeys)
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load API keys"));
  };

  useEffect(() => {
    load();
  }, []);

  const toggleScope = (s: string) => {
    setScopes((prev) => (prev.includes(s) ? prev.filter((x) => x !== s) : [...prev, s]));
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    try {
      const secret = await apiFetch<ApiKeySecret>("/v1/api-keys", {
        method: "POST",
        body: JSON.stringify({
          name,
          description,
          scopes,
          rate_limit_per_min: Number(rateLimit),
          expires_in_days: expiresInDays ? Number(expiresInDays) : null,
        }),
      });
      setRevealed(secret);
      setName("");
      setDescription("");
      setExpiresInDays("");
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create API key");
    }
  };

  const handleRotate = async (id: string) => {
    if (!confirm("Rotate this API key? The old key will immediately stop working.")) return;
    try {
      const secret = await apiFetch<ApiKeySecret>(`/v1/api-keys/${id}/rotate`, { method: "POST" });
      setRevealed(secret);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Rotate failed");
    }
  };

  const handleRevoke = async (id: string) => {
    if (!confirm("Revoke this API key permanently?")) return;
    try {
      await apiFetch(`/v1/api-keys/${id}/revoke`, { method: "POST" });
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Revoke failed");
    }
  };

  const copyKey = async (text: string) => {
    await navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-white">API Key Management</h1>
        <p className="text-sm text-slate-400">
          API keys are cryptographically generated and stored strictly as SHA-256 hashes. Secrets are shown only once.
        </p>
      </div>

      {error && <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-300">{error}</div>}

      {revealed && (
        <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-5 space-y-3">
          <div className="flex items-center justify-between">
            <div className="text-sm font-semibold text-emerald-300">
              Save your new API key now — it will not be shown again
            </div>
            <button onClick={() => setRevealed(null)} className="text-xs text-slate-400 hover:text-white cursor-pointer">
              Dismiss
            </button>
          </div>
          <div className="flex items-center gap-2 rounded-lg bg-slate-950 border border-slate-800 p-3">
            <code className="flex-1 font-mono text-xs text-emerald-300 break-all">{revealed.api_key}</code>
            <button onClick={() => copyKey(revealed.api_key)} className="btn-secondary px-2.5 py-1 text-xs">
              <Copy className="h-3.5 w-3.5" /> {copied ? "Copied!" : "Copy"}
            </button>
          </div>
          <div className="text-xs text-slate-300">
            Endpoint: <code className="font-mono text-emerald-300">{revealed.unified_endpoint}</code>
          </div>
        </div>
      )}

      <form onSubmit={handleCreate} className="card p-5 space-y-4">
        <div className="text-sm font-semibold text-white flex items-center gap-2">
          <PlusCircle className="h-4 w-4 text-emerald-400" /> Generate New API Key
        </div>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <label className="block text-xs text-slate-400 mb-1">Key Name</label>
            <input className="input" required value={name} onChange={(e) => setName(e.target.value)} placeholder="Production Billing App" />
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Description (optional)</label>
            <input className="input" value={description} onChange={(e) => setDescription(e.target.value)} placeholder="External API integration" />
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Rate Limit (req/min)</label>
            <input className="input" type="number" min={1} max={10000} value={rateLimit} onChange={(e) => setRateLimit(Number(e.target.value))} />
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Expires In Days (optional)</label>
            <input className="input" type="number" min={1} max={3650} placeholder="Never" value={expiresInDays} onChange={(e) => setExpiresInDays(e.target.value)} />
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <span className="text-xs text-slate-400">Scopes:</span>
          {ALL_SCOPES.map((s) => (
            <label key={s} className="inline-flex items-center gap-1.5 text-xs text-slate-200 cursor-pointer">
              <input type="checkbox" checked={scopes.includes(s)} onChange={() => toggleScope(s)} className="accent-emerald-500" />
              {s}
            </label>
          ))}
        </div>
        <button type="submit" disabled={scopes.length === 0} className="btn-primary">
          <KeyRound className="h-4 w-4" /> Create API Key
        </button>
      </form>

      <div className="card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-800 bg-slate-900/50 text-xs text-slate-400">
              <tr>
                <th className="px-4 py-3">Name</th>
                <th className="px-4 py-3">Prefix</th>
                <th className="px-4 py-3">Scopes</th>
                <th className="px-4 py-3">Requests</th>
                <th className="px-4 py-3">Last Used</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {keys.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-4 py-8 text-center text-slate-400">
                    No API keys generated yet.
                  </td>
                </tr>
              ) : (
                keys.map((k) => (
                  <tr key={k.id}>
                    <td className="px-4 py-3 font-medium text-white">{k.name}</td>
                    <td className="px-4 py-3 font-mono text-xs text-slate-400">{k.key_prefix}</td>
                    <td className="px-4 py-3 text-xs text-slate-300">{k.scopes}</td>
                    <td className="px-4 py-3 text-xs text-slate-300">{k.request_count}</td>
                    <td className="px-4 py-3 text-xs text-slate-400">{formatDate(k.last_used_at)}</td>
                    <td className="px-4 py-3">
                      <span
                        className={`rounded-full px-2 py-0.5 text-xs ${
                          k.is_revoked
                            ? "bg-rose-500/15 text-rose-300"
                            : "bg-emerald-500/15 text-emerald-300"
                        }`}
                      >
                        {k.is_revoked ? "Revoked" : "Active"}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      {!k.is_revoked && (
                        <div className="flex justify-end gap-1.5">
                          <button onClick={() => handleRotate(k.id)} className="btn-secondary px-2.5 py-1 text-xs">
                            <RefreshCw className="h-3.5 w-3.5" /> Rotate
                          </button>
                          <button onClick={() => handleRevoke(k.id)} className="btn-secondary px-2.5 py-1 text-xs text-rose-400">
                            <Ban className="h-3.5 w-3.5" /> Revoke
                          </button>
                        </div>
                      )}
                    </td>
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
