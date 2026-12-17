"use client";
import { createContext, useCallback, useContext, useState, type ReactNode } from "react";
type ToastContextValue = { showToast: (message: string) => void };
const ToastContext = createContext<ToastContextValue | undefined>(undefined);
export function ToastProvider({ children }: { children: ReactNode }) { const [message, setMessage] = useState<string>(); const showToast = useCallback((nextMessage: string) => setMessage(nextMessage), []); return <ToastContext.Provider value={{ showToast }}>{children}<div aria-live="polite">{message ? <div className="fixed right-4 bottom-4 rounded-md bg-ink px-4 py-3 text-sm text-white shadow-lg">{message}</div> : null}</div></ToastContext.Provider>; }
export function useToast() { const context = useContext(ToastContext); if (!context) throw new Error("useToast must be used inside ToastProvider"); return context; }
