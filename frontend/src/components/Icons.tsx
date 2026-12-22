/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import type { ReactElement } from 'react';

export type IconName = 'play' | 'replay' | 'copy' | 'check' | 'alert';

const PATHS: Record<IconName, ReactElement> = {
  play: <path d="M4.5 2.75v10.5L13 8z" fill="currentColor" stroke="none" />,
  replay: (
    <>
      <path d="M2.75 8a5.25 5.25 0 1 0 1.6-3.77" />
      <path d="M2.5 2.5v3h3" />
    </>
  ),
  copy: (
    <>
      <rect x="5.25" y="5.25" width="8.25" height="8.25" rx="1.5" />
      <path d="M10.75 5.25V3.75a1.5 1.5 0 0 0-1.5-1.5h-5.5a1.5 1.5 0 0 0-1.5 1.5v5.5a1.5 1.5 0 0 0 1.5 1.5h1.5" />
    </>
  ),
  check: <path d="M3 8.5l3.25 3.25L13 5" />,
  alert: (
    <>
      <path d="M8 4.5v4" />
      <path d="M8 11.25v.25" />
      <circle cx="8" cy="8" r="6" />
    </>
  ),
};

export function Icon({ name }: { name: IconName }) {
  return (
    <svg
      className="icon"
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {PATHS[name]}
    </svg>
  );
}
