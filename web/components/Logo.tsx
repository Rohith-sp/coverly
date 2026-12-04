export function LogoMark({ className = "h-8 w-8" }: { className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={`flex shrink-0 items-center justify-center rounded-[10px] bg-accent text-accent-ink shadow-card ${className}`}
    >
      <svg viewBox="0 0 20 20" className="h-[60%] w-[60%]" fill="currentColor">
        <rect x="2" y="3.5" width="9" height="3" rx="1.5" />
        <rect x="6" y="8.5" width="12" height="3" rx="1.5" opacity="0.8" />
        <rect x="3" y="13.5" width="8" height="3" rx="1.5" opacity="0.6" />
      </svg>
    </span>
  );
}
