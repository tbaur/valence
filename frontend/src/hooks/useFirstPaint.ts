/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { useEffect, useLayoutEffect, useState } from 'react';
import { useLocation } from 'react-router';
import { isWaiting, useDataStore } from '@/store/dataStore';
import { notePageShown } from '@/store/reloadHandoff';

/** A slow read stops holding the page back after this. The page then says what it waits for. */
const FIRST_PAINT_MS = 500;

/**
 * False until the page can be shown finished: every read it started has answered. Pages start
 * their reads when they mount, so the page renders meanwhile and is only held out of sight.
 */
export function useFirstPaint(isResumed: boolean): boolean {
  const [isReady, setIsReady] = useState(isResumed);
  const isReading = useDataStore((state) => isWaiting(state.slots));
  // The home address only redirects, so it is never a finished page.
  const isHome = useLocation().pathname === '/';

  // Before the browser paints, so there is no moment when a reload would lose the page.
  useLayoutEffect(() => {
    if (isReady) notePageShown();
  }, [isReady]);

  useEffect(() => {
    if (isReady) return;
    const timer = window.setTimeout(() => {
      setIsReady(true);
    }, FIRST_PAINT_MS);
    return () => {
      window.clearTimeout(timer);
    };
  }, [isReady]);

  useEffect(() => {
    if (isReady || isReading || isHome) return;
    // One turn later, because an answer can open a part of the page that starts its own read.
    const timer = window.setTimeout(() => {
      if (!isWaiting(useDataStore.getState().slots)) setIsReady(true);
    }, 0);
    return () => {
      window.clearTimeout(timer);
    };
  }, [isReady, isReading, isHome]);

  return isReady;
}
