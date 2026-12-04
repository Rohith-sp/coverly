// Shared class recipes built on the design tokens in app/globals.css.
const focus = "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent";

export const cardCls = "rounded-2xl border border-line bg-surface shadow-card";

export const inputCls =
  "w-full rounded-xl border border-line-strong bg-surface px-3.5 py-2.5 text-sm text-ink placeholder:text-ink-3/80 transition-colors hover:border-ink-3 focus-visible:border-accent focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-accent disabled:cursor-not-allowed disabled:opacity-60";

export const btnCls = `inline-flex items-center justify-center gap-2 rounded-xl bg-accent px-5 py-2.5 text-sm font-semibold text-accent-ink shadow-card transition-[background-color,transform] hover:bg-accent-hover active:translate-y-px ${focus} disabled:cursor-not-allowed disabled:opacity-50 disabled:active:translate-y-0`;

export const btn2Cls = `inline-flex items-center justify-center gap-1.5 rounded-xl border border-line-strong bg-surface px-3.5 py-2 text-sm font-medium text-ink transition-colors hover:bg-surface-2 active:translate-y-px ${focus} disabled:cursor-not-allowed disabled:opacity-50`;

export const btnGhostCls = `inline-flex items-center justify-center gap-1.5 rounded-lg px-2.5 py-1.5 text-sm font-medium text-ink-2 transition-colors hover:bg-surface-2 hover:text-ink ${focus} disabled:cursor-not-allowed disabled:opacity-50`;

export const btnDangerGhostCls = `inline-flex items-center justify-center rounded-lg p-2 text-ink-3 transition-colors hover:bg-bad-soft hover:text-bad ${focus} disabled:cursor-not-allowed disabled:opacity-40`;

export const iconBtnCls = `inline-flex h-8 w-8 items-center justify-center rounded-lg text-ink-3 transition-colors hover:bg-surface-2 hover:text-ink ${focus} disabled:cursor-not-allowed disabled:opacity-30 disabled:hover:bg-transparent`;

export const chipCls =
  "inline-flex items-center gap-1 rounded-full border border-line bg-surface-2 px-2.5 py-0.5 text-xs font-medium text-ink-2";

export const eyebrowCls = "text-xs font-semibold uppercase tracking-[0.12em] text-ink-3";

export const h1Cls =
  "font-display text-3xl font-semibold leading-[1.1] tracking-tight text-ink sm:text-4xl";
