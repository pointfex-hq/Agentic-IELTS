"use client";
import { setupWorker } from "msw/browser";
import { useEffect } from "react";
import { handlers } from "./handlers";
const worker = setupWorker(...handlers);
export default function MockServiceWorker() { useEffect(() => { void worker.start(); }, []); return null; }
