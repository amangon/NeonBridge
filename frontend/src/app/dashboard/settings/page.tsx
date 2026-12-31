"use client";

import { useState } from "react";
import { apiFetch } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export default function SettingsPage() {
  const { user, refreshUser } = useAuth();
  const [fullName, setFullName] = useState(user?.full_name || "");
  const [company, setCompany] = useState(user?.company || "");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [profileMsg, setProfileMsg] = useState("");
  const [pwMsg, setPwMsg] = useState("");
  const [err, setErr] = useState("");

  const saveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr("");
    setProfileMsg("");
    try {
      await apiFetch("/v1/auth/me", {
        method: "PATCH",
        body: JSON.stringify({ full_name: fullName, company }),
      });
      await refreshUser();
      setProfileMsg("Profile updated successfully.");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to update profile");
    }
  };

  const changePw = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr("");
    setPwMsg("");
    try {
      await apiFetch("/v1/auth/change-password", {
        method: "POST",
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
      });
      setCurrentPassword("");
      setNewPassword("");
      setPwMsg("Password updated successfully.");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to update password");
    }
  };

  return (
    <div className="max-w-2xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-white">Account Settings</h1>
        <p className="text-sm text-slate-400">Manage your profile, plan limits, and password.</p>
      </div>

      {err && <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-300">{err}</div>}

      <form onSubmit={saveProfile} className="card p-6 space-y-4">
        <h2 className="text-sm font-semibold text-white">Profile</h2>
        {profileMsg && <div className="text-xs text-emerald-400">{profileMsg}</div>}
        <div>
          <label className="block text-xs text-slate-400 mb-1">Email</label>
          <input className="input opacity-60" disabled value={user?.email || ""} />
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label className="block text-xs text-slate-400 mb-1">Full Name</label>
            <input className="input" value={fullName} onChange={(e) => setFullName(e.target.value)} />
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Company</label>
            <input className="input" value={company} onChange={(e) => setCompany(e.target.value)} />
          </div>
        </div>
        <div className="text-xs text-slate-400">
          Plan: <strong className="text-white uppercase">{user?.plan}</strong> • Max Connections:{" "}
          <strong className="text-white">{user?.max_connections}</strong> • Rate Limit:{" "}
          <strong className="text-white">{user?.rate_limit_per_min}/min</strong>
        </div>
        <button type="submit" className="btn-primary">Save Profile</button>
      </form>

      <form onSubmit={changePw} className="card p-6 space-y-4">
        <h2 className="text-sm font-semibold text-white">Change Password</h2>
        {pwMsg && <div className="text-xs text-emerald-400">{pwMsg}</div>}
        <input className="input" type="password" required placeholder="Current password" value={currentPassword} onChange={(e) => setCurrentPassword(e.target.value)} />
        <input className="input" type="password" minLength={8} required placeholder="New password (min 8 chars)" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} />
        <button type="submit" className="btn-secondary">Update Password</button>
      </form>
    </div>
  );
}
