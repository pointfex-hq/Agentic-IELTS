import type { Metadata } from "next";
import Link from "next/link";

import { RegisterForm } from "@/components/auth/auth-forms";

export const metadata: Metadata = { title: "Create an account" };

export default function RegisterPage() { return <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center gap-6 px-6"><h1 className="text-display text-ink">Create your account</h1><p className="text-muted">Start focused IELTS Listening practice.</p><RegisterForm /><p className="text-sm text-muted">Already have an account? <Link className="font-semibold text-brand-strong" href="/login">Log in</Link></p></main>; }
