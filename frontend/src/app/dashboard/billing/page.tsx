"use client";

import { CreditCard, Check } from "lucide-react";
import { useAuth } from "@/lib/auth";

const PLANS = [
  {
    name: "Free",
    price: "$0/mo",
    features: ["Up to 1,000 saved connection slots", "120 API requests/min", "Consistent hash routing", "Unified Explorer & SQL Workspace"],
  },
  {
    name: "Pro",
    price: "$29/mo",
    features: ["Higher active LRU pool budget", "1,000 API requests/min", "Priority scatter-gather concurrency", "Audit log retention & alerts"],
  },
  {
    name: "Enterprise",
    price: "Custom",
    features: ["Dedicated control-plane Postgres", "Redis distributed rate limiting", "SSO / SAML & SLA", "Custom shard migration tooling"],
  },
];

export default function BillingPage() {
  const { user } = useAuth();

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-white flex items-center gap-2">
          <CreditCard className="h-6 w-6 text-emerald-400" /> Billing & Plans
        </h1>
        <p className="text-sm text-slate-400">
          Current workspace plan: <strong className="text-emerald-300 uppercase">{user?.plan || "free"}</strong> •
          Max connections: <strong className="text-white">{user?.max_connections ?? 1000}</strong> •
          Rate limit: <strong className="text-white">{user?.rate_limit_per_min ?? 120}/min</strong>
        </p>
      </div>

      <div className="rounded-lg border border-sky-500/25 bg-sky-500/10 p-4 text-xs text-sky-200">
        Billing integration placeholder — plan limits are currently managed from the Platform Admin Console.
      </div>

      <div className="grid gap-5 md:grid-cols-3">
        {PLANS.map((p) => {
          const current = (user?.plan || "free").toLowerCase() === p.name.toLowerCase();
          return (
            <div key={p.name} className={`card p-6 space-y-4 ${current ? "border-emerald-500/50" : ""}`}>
              <div className="flex items-center justify-between">
                <h2 className="text-lg font-semibold text-white">{p.name}</h2>
                {current && <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-[11px] text-emerald-300">Current</span>}
              </div>
              <div className="text-3xl font-bold text-white">{p.price}</div>
              <ul className="space-y-2 text-xs text-slate-300">
                {p.features.map((f) => (
                  <li key={f} className="flex items-center gap-2">
                    <Check className="h-3.5 w-3.5 text-emerald-400 shrink-0" />
                    {f}
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </div>
    </div>
  );
}
