"use client";

import Link from "next/link";
import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { apiFetch } from "@/lib/api";

function VerifyInner() {
  const params = useSearchParams();
  const token = params.get("token");
  const [status, setStatus] = useState("Verifying email...");
  const [ok, setOk] = useState<boolean | null>(null);

  useEffect(() => {
    if (!token) {
      setStatus("Missing verification token.");
      setOk(false);
      return;
    }
    apiFetch<{ message: string }>("/v1/auth/verify-email", {
      method: "POST",
      body: JSON.stringify({ token }),
    })
      .then((res) => {
        setStatus(res.message);
        setOk(true);
      })
      .catch((err) => {
        setStatus(err instanceof Error ? err.message : "Verification failed");
        setOk(false);
      });
  }, [token]);

  return (
    <div className="w-full max-w-md card p-8 text-center">
      <h1 className="text-lg font-semibold text-white">Email Verification</h1>
      <p className={`mt-4 text-sm ${ok === true ? "text-emerald-400" : ok === false ? "text-rose-400" : "text-slate-300"}`}>
        {status}
      </p>
      <Link href="/dashboard" className="btn-primary mt-6 inline-flex">
        Continue to Dashboard
      </Link>
    </div>
  );
}

export default function VerifyEmailPage() {
  return (
    <div className="min-h-screen flex items-center justify-center bg-slate-950 px-4">
      <Suspense fallback={<div className="text-sm text-slate-400">Loading...</div>}>
        <VerifyInner />
      </Suspense>
    </div>
  );
}
