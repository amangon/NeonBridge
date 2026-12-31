export function ConnectionStatusBadge({ status }: { status: string }) {
  const styles: Record<string, string> = {
    connected: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
    degraded: "bg-amber-500/15 text-amber-300 border-amber-500/30",
    error: "bg-rose-500/15 text-rose-300 border-rose-500/30",
    disconnected: "bg-slate-500/15 text-slate-300 border-slate-500/30",
    unknown: "bg-sky-500/15 text-sky-300 border-sky-500/30",
  };
  const dots: Record<string, string> = {
    connected: "bg-emerald-400",
    degraded: "bg-amber-400",
    error: "bg-rose-400",
    disconnected: "bg-slate-400",
    unknown: "bg-sky-400",
  };

  const key = status?.toLowerCase() || "unknown";
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium capitalize ${
        styles[key] || styles.unknown
      }`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${dots[key] || dots.unknown}`} />
      {key}
    </span>
  );
}
