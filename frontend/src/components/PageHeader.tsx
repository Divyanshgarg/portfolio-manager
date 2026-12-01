import type { ReactNode } from "react";
import { Link, useNavigate } from "react-router";

export interface Crumb { label: string; to?: string }

export function PageHeader({ title, actions, back, crumbs }: {
  title: string; actions?: ReactNode; back?: { to: string; label: string }; crumbs?: Crumb[];
}) {
  const navigate = useNavigate();
  const goBack = () => {
    if (!back) return;
    // React Router keeps its history position in history.state.idx.
    const idx = (window.history.state as { idx?: number } | null)?.idx ?? 0;
    if (idx > 0) navigate(-1);
    else navigate(back.to);
  };
  return (
    <div className="mb-4">
      {crumbs && crumbs.length > 0 && (
        <nav aria-label="Breadcrumb" className="mb-1 flex flex-wrap gap-1 text-[11px] uppercase tracking-wide text-muted">
          {crumbs.map((c, i) => (
            <span key={`${c.label}-${i}`} className="flex gap-1">
              {i > 0 && <span aria-hidden="true">/</span>}
              {c.to ? <Link to={c.to} className="text-accent hover:underline">{c.label}</Link> : <span>{c.label}</span>}
            </span>
          ))}
        </nav>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          {back && (
            <button type="button" aria-label={`Back to ${back.label}`} onClick={goBack}
              className="-ml-2 flex min-h-11 min-w-11 items-center justify-center rounded-[3px] text-lg text-muted hover:bg-surface-alt hover:text-strong md:min-h-8 md:min-w-8">
              <span aria-hidden="true">←</span>
            </button>
          )}
          <h1 className="text-xl font-normal text-strong">{title}</h1>
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
    </div>
  );
}
