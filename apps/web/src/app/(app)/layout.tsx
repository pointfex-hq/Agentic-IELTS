import Link from "next/link";
import type { ReactNode } from "react";
const links = [{ href: "/tests", label: "Tests" }, { href: "/progress", label: "Progress" }];
export default function AppLayout({ children }: { children: ReactNode }) { return <><header className="border-b border-line bg-surface"><nav aria-label="Primary" className="mx-auto flex max-w-6xl items-center justify-between px-6 py-4"><Link href="/tests" className="text-lg font-bold text-ink">Agentic IELTS</Link><div className="flex gap-5">{links.map((link) => <Link key={link.href} href={link.href} className="font-medium text-muted hover:text-brand-strong">{link.label}</Link>)}</div></nav></header><main className="mx-auto w-full max-w-6xl flex-1 px-6 py-10">{children}</main></>; }
