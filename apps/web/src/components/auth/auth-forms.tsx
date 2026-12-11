"use client";

import { useEffect, useState, type FormEvent, type ReactNode } from "react";

import { apiClient } from "@/lib/api/client";
import { nextPathFromLocation, refreshSession, registerAndSignIn, signIn, type AuthResult } from "@/lib/auth/forms";

const inputClass = "rounded-md border border-line px-3 py-2";
const buttonClass = "rounded-md bg-brand px-4 py-2 font-semibold text-white hover:bg-brand-strong disabled:opacity-60";

function field(form: FormData, name: string) {
  return String(form.get(name) ?? "").trim();
}

function AuthForm({ onSubmit, submitLabel, pendingLabel, children }: { onSubmit: (form: FormData) => Promise<AuthResult>; submitLabel: string; pendingLabel: string; children: ReactNode }) {
  const [error, setError] = useState<string>();
  const [pending, setPending] = useState(false);
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setPending(true);
    setError(undefined);
    const result = await onSubmit(new FormData(event.currentTarget));
    if (result.ok) {
      // A full load lets the route guard see the new httpOnly cookie.
      window.location.assign(nextPathFromLocation());
      return;
    }
    setError(result.message);
    setPending(false);
  };
  return <form onSubmit={(event) => void submit(event)} className="grid gap-4 rounded-xl border border-line bg-surface p-6 shadow-sm">
    {children}
    {error && <p role="alert" className="rounded-md bg-red-50 p-3 text-sm text-red-800">{error}</p>}
    <button className={buttonClass} type="submit" disabled={pending}>{pending ? pendingLabel : submitLabel}</button>
  </form>;
}

export function LoginForm() {
  useEffect(() => {
    // The access cookie lasts 60 minutes; a valid refresh cookie signs the learner straight back in.
    let active = true;
    void refreshSession(apiClient).then((renewed) => {
      if (renewed && active) window.location.assign(nextPathFromLocation());
    });
    return () => { active = false; };
  }, []);
  return <AuthForm submitLabel="Continue" pendingLabel="Signing in…" onSubmit={(form) => signIn(apiClient, { email: field(form, "email"), password: String(form.get("password") ?? "") })}>
    <label className="grid gap-1 font-medium">Email<input name="email" className={inputClass} type="email" autoComplete="email" required /></label>
    <label className="grid gap-1 font-medium">Password<input name="password" className={inputClass} type="password" autoComplete="current-password" required /></label>
  </AuthForm>;
}

export function RegisterForm() {
  return <AuthForm submitLabel="Create account" pendingLabel="Creating account…" onSubmit={(form) => registerAndSignIn(apiClient, { display_name: field(form, "display_name"), email: field(form, "email"), password: String(form.get("password") ?? "") })}>
    <label className="grid gap-1 font-medium">Display name<input name="display_name" className={inputClass} autoComplete="name" required /></label>
    <label className="grid gap-1 font-medium">Email<input name="email" className={inputClass} type="email" autoComplete="email" required /></label>
    <label className="grid gap-1 font-medium">Password<input name="password" className={inputClass} type="password" autoComplete="new-password" required /></label>
  </AuthForm>;
}
