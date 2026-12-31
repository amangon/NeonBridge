import Link from "next/link";
import { ArrowRight, Database, KeyRound, Lock, Search, ShieldCheck, Waypoints } from "lucide-react";

const FEATURES = [
  {
    icon: Database,
    title: "Multi-Neon Connectivity",
    desc: "Connect 1, 5, 10, 20, or more independent Neon PostgreSQL databases using standard connection strings.",
  },
  {
    icon: Waypoints,
    title: "Deterministic Routing",
    desc: "Hash partitioning, explicit table rules, shard record registry, pooling, retries, and circuit breakers built in.",
  },
  {
    icon: Search,
    title: "Unified Search & Merge",
    desc: "Query across selected databases with bounded concurrency, central sorting, pagination, and degraded-mode handling.",
  },
  {
    icon: KeyRound,
    title: "Scoped API Keys",
    desc: "Cryptographically generated keys stored strictly as SHA-256 hashes with scopes, rotation, revocation, and rate limits.",
  },
  {
    icon: Lock,
    title: "Encrypted Credentials",
    desc: "Connection strings are Fernet-encrypted at rest, never logged, and never exposed back to clients or admins.",
  },
  {
    icon: ShieldCheck,
    title: "Strict Tenant Isolation",
    desc: "Every account owns an isolated namespace—your databases, API keys, usage, and logs are inaccessible to others.",
  },
];

export default function LandingPage() {
  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800/80 bg-slate-950/80 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between px-6">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-emerald-500/20 text-emerald-400 border border-emerald-500/30">
              <Database className="h-4 w-4" />
            </div>
            <span className="text-base font-semibold tracking-tight">NeonBridge</span>
          </div>
          <div className="flex items-center gap-3">
            <Link href="/login" className="btn-secondary">
              Log in
            </Link>
            <Link href="/signup" className="btn-primary">
              Get Started <ArrowRight className="h-4 w-4" />
            </Link>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-6 py-20">
        <div className="mx-auto max-w-3xl text-center">
          <span className="inline-flex items-center gap-2 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-3 py-1 text-xs font-medium text-emerald-300">
            Multi-Tenant PostgreSQL API Gateway
          </span>
          <h1 className="mt-6 text-4xl font-bold tracking-tight text-white sm:text-6xl">
            Connect multiple Neon databases behind{" "}
            <span className="text-emerald-400">one unified API</span>
          </h1>
          <p className="mt-6 text-lg text-slate-400 leading-relaxed">
            Register, paste your Neon PostgreSQL connection strings, and receive a single
            authenticated gateway endpoint and API key. Built with encryption at rest,
            deterministic routing, SSRF defense, and real-time monitoring.
          </p>
          <div className="mt-8 flex flex-wrap items-center justify-center gap-4">
            <Link href="/signup" className="btn-primary px-6 py-3 text-base">
              Create Free Account <ArrowRight className="h-4 w-4" />
            </Link>
            <Link href="/login" className="btn-secondary px-6 py-3 text-base">
              Open Dashboard
            </Link>
          </div>
        </div>

        <div className="mt-20 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURES.map((f) => {
            const Icon = f.icon;
            return (
              <div key={f.title} className="card p-6">
                <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-emerald-500/15 text-emerald-400 border border-emerald-500/25">
                  <Icon className="h-5 w-5" />
                </div>
                <h2 className="mt-4 text-base font-semibold text-white">{f.title}</h2>
                <p className="mt-2 text-sm text-slate-400 leading-relaxed">{f.desc}</p>
              </div>
            );
          })}
        </div>

        <div className="mt-16 card p-6 sm:p-8">
          <div className="grid gap-8 lg:grid-cols-2 items-center">
            <div>
              <h3 className="text-xl font-semibold text-white">Simple Integration for Any External App</h3>
              <p className="mt-2 text-sm text-slate-400">
                Drop two environment variables into your backend, billing software, or SaaS app.
                Your raw PostgreSQL credentials never leave the encrypted gateway.
              </p>
            </div>
            <pre className="overflow-x-auto rounded-lg bg-slate-900 border border-slate-800 p-4 text-xs text-emerald-300 font-mono">
{`DATABASE_GATEWAY_URL=https://api.example.com/v1
DATABASE_GATEWAY_API_KEY=nb_live_your_generated_key

curl -H "X-API-Key: $DATABASE_GATEWAY_API_KEY" \\
  "$DATABASE_GATEWAY_URL/data/search?table=invoices&column=customer&q=Acme"`}
            </pre>
          </div>
        </div>
      </main>
    </div>
  );
}
