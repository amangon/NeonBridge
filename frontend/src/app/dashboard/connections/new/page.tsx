"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ArrowLeft, CheckCircle2, Lock, PlugZap } from "lucide-react";
import { apiFetch } from "@/lib/api";

export default function NewConnectionPage() {
  const router = useRouter();
  const [name, setName] = useState("");
  const [connectionUri, setConnectionUri] = useState("");
  const [role, setRole] = useState("shard");
  const [storageGb, setStorageGb] = useState("1");
  const [notes, setNotes] = useState("");
  const [testing, setTesting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testResult, setTestResult] = useState<{ ok: boolean; msg: string } | null>(null);
  const [error, setError] = useState("");

  const handleTest = async () => {
    setError("");
    setTestResult(null);
    setTesting(true);
    try {
      const res = await apiFetch<{
        ok: boolean;
        latency_ms?: number;
        pg_version?: string;
        database_name?: string;
        error?: string;
      }>("/v1/connections/test-uri", {
        method: "POST",
        body: JSON.stringify({ connection_uri: connectionUri }),
      });
      if (res.ok) {
        setTestResult({
          ok: true,
          msg: `Success! Connected to ${res.database_name} in ${res.latency_ms} ms (${res.pg_version || "PostgreSQL"}).`,
        });
      } else {
        setTestResult({ ok: false, msg: res.error || "Connection test failed." });
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Test failed");
    } finally {
      setTesting(false);
    }
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setSaving(true);
    try {
      const limitBytes = Math.max(1, Number(storageGb) || 1) * 1024 * 1024 * 1024;
      await apiFetch("/v1/connections", {
        method: "POST",
        body: JSON.stringify({
          name,
          connection_uri: connectionUri,
          role,
          storage_limit_bytes: limitBytes,
          notes,
          test_before_save: false,
        }),
      });
      router.push("/dashboard/connections");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save connection");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="max-w-2xl space-y-6">
      <div className="flex items-center gap-3">
        <Link href="/dashboard/connections" className="btn-secondary px-2.5 py-1.5">
          <ArrowLeft className="h-4 w-4" />
        </Link>
        <div>
          <h1 className="text-2xl font-semibold text-white">Add Neon Connection</h1>
          <p className="text-sm text-slate-400">
            Paste a standard Neon PostgreSQL connection string (not a Neon management API key).
          </p>
        </div>
      </div>

      <div className="rounded-lg border border-emerald-500/25 bg-emerald-500/10 p-4 flex gap-3 text-xs text-emerald-200">
        <Lock className="h-4 w-4 shrink-0 mt-0.5 text-emerald-400" />
        <div>
          Your connection string is <strong>encrypted at rest</strong> using Fernet encryption, scrubbed from all logs,
          and never sent back to the browser after saving.
        </div>
      </div>

      {error && <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-300">{error}</div>}
      {testResult && (
        <div
          className={`rounded-lg border p-3 text-xs flex items-center gap-2 ${
            testResult.ok
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
              : "border-rose-500/30 bg-rose-500/10 text-rose-300"
          }`}
        >
          {testResult.ok && <CheckCircle2 className="h-4 w-4 shrink-0" />}
          {testResult.msg}
        </div>
      )}

      <form onSubmit={handleSave} className="card p-6 space-y-5">
        <div>
          <label className="block text-xs font-medium text-slate-300 mb-1.5">Connection Name</label>
          <input
            className="input"
            required
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Neon Shard US-East 01"
          />
        </div>

        <div>
          <label className="block text-xs font-medium text-slate-300 mb-1.5">PostgreSQL Connection String</label>
          <input
            className="input font-mono text-xs"
            type="password"
            required
            value={connectionUri}
            onChange={(e) => setConnectionUri(e.target.value)}
            placeholder="postgresql://user:password@ep-example.us-east-2.aws.neon.tech/neondb?sslmode=require"
          />
          <p className="mt-1 text-[11px] text-slate-500">
            Requires <code className="text-slate-300">sslmode=require</code>. Private/loopback/metadata hosts are blocked by SSRF policy.
          </p>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1.5">Database Role</label>
            <select className="input" value={role} onChange={(e) => setRole(e.target.value)}>
              <option value="shard">Shard</option>
              <option value="primary">Primary</option>
              <option value="read_replica">Read Replica</option>
              <option value="archive">Archive</option>
              <option value="analytics">Analytics</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1.5">Storage Capacity Limit (GB)</label>
            <input
              className="input"
              type="number"
              min="0.1"
              step="0.5"
              value={storageGb}
              onChange={(e) => setStorageGb(e.target.value)}
            />
          </div>
        </div>

        <div>
          <label className="block text-xs font-medium text-slate-300 mb-1.5">Notes (optional)</label>
          <input
            className="input"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Region, purpose, or tenant group"
          />
        </div>

        <div className="flex flex-wrap items-center gap-3 pt-2">
          <button
            type="button"
            onClick={handleTest}
            disabled={!connectionUri || testing}
            className="btn-secondary"
          >
            <PlugZap className="h-4 w-4" />
            {testing ? "Testing..." : "Test Connection"}
          </button>
          <button type="submit" disabled={saving} className="btn-primary">
            {saving ? "Encrypting & Saving..." : "Save Connection"}
          </button>
        </div>
      </form>
    </div>
  );
}
