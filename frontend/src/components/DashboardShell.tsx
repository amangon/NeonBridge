"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Activity,
  BookOpen,
  CreditCard,
  Database,
  FolderTree,
  GitBranch,
  HardDrive,
  KeyRound,
  Layers,
  LayoutDashboard,
  LogOut,
  PlusCircle,
  ScrollText,
  Search,
  Settings,
  ShieldCheck,
  TerminalSquare,
  Waypoints,
} from "lucide-react";
import { useAuth } from "@/lib/auth";

const NAV_ITEMS = [
  { href: "/dashboard", label: "Overview", icon: LayoutDashboard },
  { href: "/dashboard/connections", label: "Database Connections", icon: Database },
  { href: "/dashboard/connections/new", label: "Add Connection", icon: PlusCircle },
  { href: "/dashboard/explorer", label: "Database Explorer", icon: FolderTree },
  { href: "/dashboard/sql", label: "SQL Workspace", icon: TerminalSquare },
  { href: "/dashboard/search", label: "Multi-DB Search", icon: Search },
  { href: "/dashboard/distribution", label: "Shard Distribution", icon: GitBranch },
  { href: "/dashboard/schemas", label: "Unified Tables", icon: Layers },
  { href: "/dashboard/api-settings", label: "Unified API", icon: Waypoints },
  { href: "/dashboard/api-keys", label: "API Keys", icon: KeyRound },
  { href: "/dashboard/analytics", label: "Usage Analytics", icon: Activity },
  { href: "/dashboard/storage", label: "Storage Monitor", icon: HardDrive },
  { href: "/dashboard/logs", label: "Query History", icon: ScrollText },
  { href: "/dashboard/docs", label: "API Documentation", icon: BookOpen },
  { href: "/dashboard/billing", label: "Billing & Plans", icon: CreditCard },
  { href: "/dashboard/settings", label: "Account Settings", icon: Settings },
];

export function DashboardShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { user, logout } = useAuth();

  const handleLogout = async () => {
    await logout();
    router.push("/login");
  };

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex">
      <aside className="hidden md:flex w-64 shrink-0 flex-col border-r border-slate-800/80 bg-slate-950/90">
        <div className="flex h-16 items-center gap-2.5 px-5 border-b border-slate-800/80">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-emerald-500/20 text-emerald-400 border border-emerald-500/30">
            <Database className="h-4 w-4" />
          </div>
          <div>
            <div className="text-sm font-semibold tracking-tight text-white">NeonBridge</div>
            <div className="text-[11px] text-slate-400">Unified DB Gateway</div>
          </div>
        </div>

        <nav className="flex-1 overflow-y-auto px-3 py-4 space-y-1">
          {NAV_ITEMS.map((item) => {
            const active =
              item.href === "/dashboard"
                ? pathname === "/dashboard"
                : pathname === item.href || (item.href !== "/dashboard/connections" && pathname.startsWith(item.href));
            const Icon = item.icon;
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition ${
                  active
                    ? "bg-emerald-500/15 text-emerald-300 border border-emerald-500/25"
                    : "text-slate-400 hover:text-slate-100 hover:bg-slate-900 border border-transparent"
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" />
                {item.label}
              </Link>
            );
          })}

          {user?.role === "admin" && (
            <Link
              href="/dashboard/admin"
              className={`flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition ${
                pathname.startsWith("/dashboard/admin")
                  ? "bg-amber-500/15 text-amber-300 border border-amber-500/25"
                  : "text-amber-400/90 hover:text-amber-300 hover:bg-slate-900 border border-transparent"
              }`}
            >
              <ShieldCheck className="h-4 w-4 shrink-0" />
              Admin Console
            </Link>
          )}
        </nav>

        <div className="border-t border-slate-800/80 p-3">
          <div className="rounded-lg bg-slate-900/70 border border-slate-800 p-3 mb-2">
            <div className="text-xs font-medium text-white truncate">{user?.full_name || "Account"}</div>
            <div className="text-[11px] text-slate-400 truncate">{user?.email}</div>
            <div className="mt-1.5 flex items-center gap-1.5">
              <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-medium uppercase text-emerald-300">
                {user?.plan || "free"}
              </span>
              {!user?.is_verified && (
                <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] text-amber-300">
                  unverified
                </span>
              )}
            </div>
          </div>
          <button
            onClick={handleLogout}
            className="flex w-full items-center justify-center gap-2 rounded-lg border border-slate-800 px-3 py-2 text-xs text-slate-300 hover:bg-slate-900 hover:text-white transition cursor-pointer"
          >
            <LogOut className="h-3.5 w-3.5" />
            Sign Out
          </button>
        </div>
      </aside>

      <main className="flex-1 min-w-0">
        <header className="flex h-16 items-center justify-between border-b border-slate-800/80 bg-slate-950/80 px-6 backdrop-blur">
          <div className="flex items-center gap-3 md:hidden">
            <Database className="h-5 w-5 text-emerald-400" />
            <span className="font-semibold">NeonBridge</span>
          </div>
          <div className="hidden md:block text-xs text-slate-400">
            Multi-tenant PostgreSQL Gateway • Isolated Encryption & Routing
          </div>
          <div className="flex items-center gap-3">
            <Link
              href="/dashboard/connections/new"
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500 px-3.5 py-1.5 text-xs font-semibold text-slate-950 hover:bg-emerald-400 transition"
            >
              <PlusCircle className="h-3.5 w-3.5" />
              Connect Neon DB
            </Link>
          </div>
        </header>
        <div className="p-6 max-w-7xl mx-auto">{children}</div>
      </main>
    </div>
  );
}
