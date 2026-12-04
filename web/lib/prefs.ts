"use client";

import { useCallback, useSyncExternalStore } from "react";

export type Theme = "system" | "light" | "dark";
import type { Language, Level } from "@/lib/api";

export const THEME_KEY = "coverly-theme";
export const MOTION_KEY = "coverly-motion";
export const DEFAULTS_KEY = "coverly-plan-defaults";

export interface PlanDefaults {
  level?: Level;
  language?: Language;
  budgetHours?: string;
}

function read(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function write(key: string, value: string | null): void {
  try {
    if (value === null) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, value);
  } catch {
    // storage unavailable (private mode): the choice still applies for this page view
  }
}

const listeners = new Set<() => void>();
function emit(): void {
  listeners.forEach((l) => l());
}
function subscribe(cb: () => void): () => void {
  listeners.add(cb);
  const onStorage = (e: StorageEvent) => {
    if (e.key === null || e.key === THEME_KEY || e.key === MOTION_KEY) {
      applyDom();
      cb();
    }
  };
  window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(cb);
    window.removeEventListener("storage", onStorage);
  };
}

function readTheme(): Theme {
  const v = read(THEME_KEY);
  return v === "light" || v === "dark" ? v : "system";
}
function readMotion(): boolean {
  return read(MOTION_KEY) === "reduce";
}

function applyDom(): void {
  const root = document.documentElement;
  const t = readTheme();
  if (t === "system") root.removeAttribute("data-theme");
  else root.setAttribute("data-theme", t);
  if (readMotion()) root.setAttribute("data-motion", "reduce");
  else root.removeAttribute("data-motion");
}

export function useTheme(): [Theme, (t: Theme) => void] {
  const theme = useSyncExternalStore(subscribe, readTheme, () => "system" as Theme);
  const set = useCallback((t: Theme) => {
    write(THEME_KEY, t === "system" ? null : t);
    applyDom();
    emit();
  }, []);
  return [theme, set];
}

export function useReduceMotion(): [boolean, (v: boolean) => void] {
  const on = useSyncExternalStore(subscribe, readMotion, () => false);
  const set = useCallback((v: boolean) => {
    write(MOTION_KEY, v ? "reduce" : null);
    applyDom();
    emit();
  }, []);
  return [on, set];
}

export function loadPlanDefaults(): PlanDefaults {
  const raw = read(DEFAULTS_KEY);
  if (!raw) return {};
  try {
    const o = JSON.parse(raw) as Record<string, unknown>;
    const out: PlanDefaults = {};
    if (o.level === "beginner" || o.level === "interview" || o.level === "deep") out.level = o.level;
    if (o.language === "en" || o.language === "hi" || o.language === "both") out.language = o.language;
    if (typeof o.budgetHours === "string") out.budgetHours = o.budgetHours;
    return out;
  } catch {
    return {};
  }
}

export function savePlanDefaults(d: PlanDefaults): void {
  write(DEFAULTS_KEY, JSON.stringify(d));
}

/** Runs before first paint (inlined in <head>). Keep tiny and dependency-free. */
export const PRE_PAINT_SCRIPT = `(function(){try{var r=document.documentElement,l=localStorage,t=l.getItem("${THEME_KEY}");if(t==="light"||t==="dark")r.setAttribute("data-theme",t);if(l.getItem("${MOTION_KEY}")==="reduce")r.setAttribute("data-motion","reduce")}catch(e){}})()`;
