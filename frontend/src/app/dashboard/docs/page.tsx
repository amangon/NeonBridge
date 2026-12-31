"use client";

import { API_URL } from "@/lib/api";

export default function DocsPage() {
  return (
    <div className="max-w-4xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-white">API Documentation</h1>
        <p className="text-sm text-slate-400">Integrate any external application with your unified NeonBridge gateway.</p>
      </div>

      <div className="card p-6 space-y-3">
        <h2 className="text-sm font-semibold text-white">Environment Variables</h2>
        <pre className="overflow-x-auto rounded-lg bg-slate-900 border border-slate-800 p-4 text-xs text-emerald-300 font-mono">
{`DATABASE_GATEWAY_URL=${API_URL}/v1
DATABASE_GATEWAY_API_KEY=nb_live_your_generated_key`}
        </pre>
      </div>

      <div className="card p-6 space-y-3">
        <h2 className="text-sm font-semibold text-white">1. List Authorized Databases</h2>
        <pre className="overflow-x-auto rounded-lg bg-slate-900 border border-slate-800 p-4 text-xs text-slate-200 font-mono">
{`curl -H "X-API-Key: $DATABASE_GATEWAY_API_KEY" \\
  "$DATABASE_GATEWAY_URL/databases"`}
        </pre>
      </div>

      <div className="card p-6 space-y-3">
        <h2 className="text-sm font-semibold text-white">2. Insert Record (Deterministic Routing)</h2>
        <pre className="overflow-x-auto rounded-lg bg-slate-900 border border-slate-800 p-4 text-xs text-slate-200 font-mono">
{`curl -X POST "$DATABASE_GATEWAY_URL/data/insert" \\
  -H "Content-Type: application/json" \\
  -H "X-API-Key: $DATABASE_GATEWAY_API_KEY" \\
  -d '{
    "table": "invoices",
    "partition_key": "org_42",
    "record_key": "inv_1001",
    "data": { "id": "inv_1001", "customer": "Acme", "total": 199.50 }
  }'`}
        </pre>
      </div>

      <div className="card p-6 space-y-3">
        <h2 className="text-sm font-semibold text-white">3. Unified Search Across Connected Databases</h2>
        <pre className="overflow-x-auto rounded-lg bg-slate-900 border border-slate-800 p-4 text-xs text-slate-200 font-mono">
{`curl -H "X-API-Key: $DATABASE_GATEWAY_API_KEY" \\
  "$DATABASE_GATEWAY_URL/data/search?table=invoices&column=customer&q=Acme&sort_by=id&sort_dir=asc&limit=25"`}
        </pre>
      </div>

      <div className="card p-6 space-y-3">
        <h2 className="text-sm font-semibold text-white">4. Parameterized Query</h2>
        <pre className="overflow-x-auto rounded-lg bg-slate-900 border border-slate-800 p-4 text-xs text-slate-200 font-mono">
{`curl -X POST "$DATABASE_GATEWAY_URL/query" \\
  -H "Content-Type: application/json" \\
  -H "X-API-Key: $DATABASE_GATEWAY_API_KEY" \\
  -d '{
    "sql": "SELECT id, customer, total FROM invoices WHERE org_id = %s LIMIT 50",
    "params": ["org_42"],
    "read_only": true
  }'`}
        </pre>
        <p className="text-xs text-slate-400">
          Interactive OpenAPI schema is also available at{" "}
          <a href={`${API_URL}/docs`} target="_blank" rel="noreferrer" className="text-emerald-400 underline">
            {API_URL}/docs
          </a>.
        </p>
      </div>
    </div>
  );
}
