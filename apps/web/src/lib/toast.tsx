"use client";
import { createContext, useCallback, useContext, useState, type ReactNode } from "react";
type ToastContextValue = { showToast: (message: string) => void };
const ToastContext = createContext<ToastContextValue | undefined>(undefined);
export function ToastProvider({ children }: { children: ReactNode }) { const [message, setMessage] = useState<string>(); const showToast = useCallback((nextMessage: string) => setMessage(nextMessage), []); return <ToastContext.Provider value={{ showToast }}>{children}{message ? <div aria-live="polite" className="fixed right-4 bottom-4 rounded-md bg-slate-900 px-4 py-3 text-sm text-white shadow-lg">{message}</div> : null}</ToastContext.Provider>; }
export function useToast() { const context = useContext(ToastContext); if (!context) throw new Error("useToast must be used inside ToastProvider"); return context; }
