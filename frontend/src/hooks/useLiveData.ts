/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { useEffect } from 'react';
import { useDataStore } from '@/store/dataStore';

/** Music changes without Valence, so a page that stays open asks the players this often. */
const LIVE_MS = 20_000;

/** Reads what the players do again while the page is visible, and when it becomes visible again. */
export function useLiveData(): void {
  useEffect(() => {
    const refresh = () => {
      if (document.visibilityState === 'visible') useDataStore.getState().reloadLive();
    };
    const timer = window.setInterval(refresh, LIVE_MS);
    document.addEventListener('visibilitychange', refresh);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', refresh);
    };
  }, []);
}
