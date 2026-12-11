"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

export function Logo({ href = "/" }: { href?: string }) {
  return (
    <Link href={href} className="inline-flex items-center gap-2 font-display text-xl font-semibold tracking-tight">
      <svg width="26" height="26" viewBox="0 0 32 32" aria-hidden>
        <rect x="2" y="6" width="28" height="22" rx="7" fill="var(--color-accent)" />
        <rect x="11" y="3" width="10" height="5" rx="2" fill="var(--color-accent)" />
        <circle cx="16" cy="17" r="6.5" fill="none" stroke="#fff" strokeWidth="2.4" />
        <circle cx="13.8" cy="16" r="1" fill="#fff" />
        <circle cx="18.2" cy="16" r="1" fill="#fff" />
        <path d="M13.6 19.1c1.3 1.2 3.5 1.2 4.8 0" stroke="#fff" strokeWidth="1.4" fill="none" strokeLinecap="round" />
      </svg>
      EventFace
    </Link>
  );
}

export function Spinner({ className = "" }: { className?: string }) {
  return (
    <span
      className={`inline-block h-4 w-4 animate-spin rounded-full border-2 border-current border-r-transparent ${className}`}
      role="status"
      aria-label="Loading"
    />
  );
}

export function ErrorNote({ children }: { children: React.ReactNode }) {
  if (!children) return null;
  return (
    <p role="alert" className="rounded-xl border border-bad/20 bg-bad/5 px-3.5 py-2.5 text-sm text-bad">
      {children}
    </p>
  );
}

/** Two-tap confirm: first tap arms, second tap runs. Resets after 3 s. */
export function ConfirmButton({
  onConfirm, children, confirmText = "Tap again to confirm", className = "btn-danger", disabled,
}: {
  onConfirm: () => void | Promise<void>; children: React.ReactNode; confirmText?: string;
  className?: string; disabled?: boolean;
}) {
  const [armed, setArmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const t = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => { if (t.current) clearTimeout(t.current); }, []);
  return (
    <button
      type="button"
      className={className}
      disabled={disabled || busy}
      onClick={async () => {
        if (!armed) {
          setArmed(true);
          t.current = setTimeout(() => setArmed(false), 3000);
          return;
        }
        if (t.current) clearTimeout(t.current);
        setArmed(false);
        setBusy(true);
        try { await onConfirm(); } finally { setBusy(false); }
      }}
    >
      {busy ? <Spinner /> : null}
      {armed ? confirmText : children}
    </button>
  );
}

export function ProgressBar({ value, tone = "accent" }: { value: number; tone?: "accent" | "good" }) {
  const pct = Math.max(0, Math.min(100, value * 100));
  return (
    <div className="h-2.5 w-full overflow-hidden rounded-full bg-line" role="progressbar" aria-valuenow={Math.round(pct)} aria-valuemin={0} aria-valuemax={100}>
      <div className={`h-full rounded-full transition-[width] duration-300 ${tone === "good" ? "bg-good" : "bg-accent"}`} style={{ width: `${pct}%` }} />
    </div>
  );
}
