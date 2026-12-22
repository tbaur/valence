/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import type { ReactNode } from 'react';

interface PageStateProps {
  error?: string;
  hasData: boolean;
  /** Left out by a page that always has something to show. */
  isEmpty?: boolean;
  emptyText?: string;
  children: ReactNode;
}

/** Error, first load, and empty states, so every page shows them the same way. */
export function PageState({ error, hasData, isEmpty, emptyText, children }: PageStateProps) {
  return (
    <>
      {error ? (
        <div className="error-banner" role="alert">
          {error}
        </div>
      ) : null}
      {!hasData && !error ? <div className="empty">Loading…</div> : null}
      {hasData && isEmpty ? <div className="empty">{emptyText}</div> : null}
      {hasData && !isEmpty ? children : null}
    </>
  );
}
