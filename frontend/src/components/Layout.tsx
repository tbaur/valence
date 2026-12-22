/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { useEffect, useId, type ReactNode } from 'react';
import { Link } from 'react-router';
import type { Tone } from '@/lib/group';

/** One step on the way to a page. Sidebar sections have no page, so they have no link. */
interface Crumb {
  label: string;
  to?: string;
}

interface PageHeadProps {
  /** The steps above this page. The page title is added as the last step. */
  crumbs: Crumb[];
  title: string;
  sub?: ReactNode;
  actions?: ReactNode;
  /** Artwork shown beside the title. */
  media?: ReactNode;
}

/** The top of every page: where it sits, its title, one line about it, and its buttons. */
export function PageHead({ crumbs, title, sub, actions, media }: PageHeadProps) {
  useEffect(() => {
    document.title = `${title} | Valence`;
  }, [title]);

  return (
    <header className="page-head">
      <Breadcrumbs crumbs={crumbs} current={title} />
      <div className="page-head-row">
        {media}
        <div className="page-head-text">
          <h1>{title}</h1>
          {sub ? <p className="page-sub">{sub}</p> : null}
        </div>
        {actions ? <div className="page-actions">{actions}</div> : null}
      </div>
    </header>
  );
}

function Breadcrumbs({ crumbs, current }: { crumbs: Crumb[]; current: string }) {
  return (
    <nav className="crumbs" aria-label="Breadcrumb">
      <ol>
        {crumbs.map((crumb) => (
          <li key={crumb.label}>
            {crumb.to ? <Link to={crumb.to}>{crumb.label}</Link> : <span>{crumb.label}</span>}
          </li>
        ))}
        <li aria-current="page">{current}</li>
      </ol>
    </nav>
  );
}

interface SectionProps {
  title: string;
  hint?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
}

/**
 * A titled block of rows, like a group in System Settings. The hint sits below the rows, so
 * blocks side by side start at the same height.
 */
export function Section({ title, hint, actions, children }: SectionProps) {
  const id = useId();
  return (
    <section aria-labelledby={id}>
      <div className="section-head">
        <h2 id={id}>{title}</h2>
        {actions}
      </div>
      {children}
      {hint ? <p className="section-hint">{hint}</p> : null}
    </section>
  );
}

export function StatusDot({ tone, label }: { tone: Tone; label: string }) {
  return (
    <span className="status" data-tone={tone}>
      <span className="status-dot" aria-hidden="true" />
      {label}
    </span>
  );
}

export function Equalizer() {
  return (
    <span className="eq" aria-hidden="true">
      <span />
      <span />
      <span />
    </span>
  );
}

interface ArtProps {
  src: string;
  /** playlist, album, station, or track. Picks the placeholder when there is no picture. */
  kind: string;
  size: 'sm' | 'md' | 'lg' | 'xl';
}

export function Art({ src, kind, size }: ArtProps) {
  return src ? (
    <img
      className={`art art-${size}`}
      src={src}
      alt=""
      loading="lazy"
      referrerPolicy="no-referrer"
    />
  ) : (
    <span className={`art art-${size} art-empty`} data-kind={kind} aria-hidden="true" />
  );
}
