"use client";
import { useEffect } from "react";
export default function ErrorPage({ error, reset }: { error: Error; reset: () => void }) { useEffect(() => { console.error(error); }, [error]); return <main className="mx-auto flex min-h-screen max-w-xl flex-col justify-center gap-4 px-6"><h1 className="text-2xl font-bold">Something went wrong</h1><p className="text-slate-700">Please try again. If the problem continues, return to the test lobby.</p><button className="w-fit rounded-md bg-teal-700 px-4 py-2 font-semibold text-white" onClick={reset}>Try again</button></main>; }
