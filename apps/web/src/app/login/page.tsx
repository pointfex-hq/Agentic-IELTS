import type { Metadata } from "next";
import Link from "next/link";

import { LoginForm } from "@/components/auth/auth-forms";

export const metadata: Metadata = { title: "Sign in" };

export default function LoginPage() { return <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center gap-6 px-6"><h1 className="text-display text-ink">Welcome back</h1><p className="text-muted">Sign in to continue your Listening practice.</p><LoginForm /><p className="text-sm text-muted">New here? <Link className="font-semibold text-brand-strong" href="/register">Create an account</Link></p></main>; }
