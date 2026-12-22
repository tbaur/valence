/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { isLoopback } from '@/lib/links';

/** Shown where links are copied, when the page was opened under a name no phone can reach. */
export function LinkNote({ hostname = window.location.hostname }: { hostname?: string }) {
  if (!isLoopback(hostname)) return null;
  return (
    <p className="link-note" role="note">
      Links copied here work only on this computer, because the page is open at {hostname}. Open
      Valence at its network address before you copy a link for a phone.
    </p>
  );
}
