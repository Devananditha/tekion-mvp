import { useState, type ReactNode } from "react";

/** A floating holo box: glass, corner brackets, a header that collapses it, and a highlight when it's the one that matters. */
export function FloatBox({
  title,
  meta,
  children,
  testid,
  tone,
  className = "",
  defaultOpen = true,
}: {
  title: ReactNode;
  meta?: ReactNode;
  children: ReactNode;
  testid?: string;
  tone?: "alert" | "focus";
  className?: string;
  defaultOpen?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <section className={`fbox ${tone ?? ""} ${open ? "" : "closed"} ${className}`} data-testid={testid}>
      <header className="fbox-h">
        <button className="fbox-toggle" onClick={() => setOpen(!open)} aria-expanded={open} title={open ? "Hide" : "Show"}>
          <span className="fbox-title">{title}</span>
          <svg className="chev" viewBox="0 0 12 12" aria-hidden="true">
            <path d="M3 4.5 6 7.5 9 4.5" fill="none" stroke="currentColor" strokeWidth="1.5" />
          </svg>
        </button>
        {meta && <span className="fbox-meta">{meta}</span>}
      </header>
      {open && <div className="fbox-body">{children}</div>}
    </section>
  );
}
