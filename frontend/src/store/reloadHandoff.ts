/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 *
 * Carries what the page has read across a reload, so the first frame of the new page is the
 * page as it was, not an empty one that fills in.
 *
 * The old page writes to the tab's sessionStorage as it goes away. The new page takes that out
 * once, shows it, and reads everything from Valence as usual.
 */

import { isRecord, SHAPES } from '@/api/shapes';
import { useDataStore, type ResourceName, type Resources } from '@/store/dataStore';

const STORAGE_KEY = 'valence.reload';
/** Longer than a reload takes. Anything older is a tab that came back later. */
const MAX_AGE_MS = 10_000;
/** The name of the built script, which changes with every build that changes the page. */
const BUILD = import.meta.url;

/** The page is on screen, and its data did not break it. */
let isShown = false;

function write(): void {
  // This page has not been shown yet, so it has nothing complete to pass on.
  if (!isShown) return;
  const { slots } = useDataStore.getState();
  const data = Object.fromEntries(
    Object.entries(slots)
      .filter(([, slot]) => slot.data !== undefined)
      .map(([name, slot]) => [name, slot.data]),
  );
  if (Object.keys(data).length === 0) return;
  try {
    window.sessionStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({ build: BUILD, at: Date.now(), data }),
    );
  } catch {
    // Storage is full or turned off. The next page opens from Valence.
  }
}

function takeOut(): unknown {
  try {
    const raw = window.sessionStorage.getItem(STORAGE_KEY);
    window.sessionStorage.removeItem(STORAGE_KEY);
    return raw === null ? null : JSON.parse(raw);
  } catch {
    return null;
  }
}

function dataFrom(saved: unknown): Partial<Resources> | null {
  if (!isRecord(saved) || saved.build !== BUILD || typeof saved.at !== 'number') return null;
  if (Math.abs(Date.now() - saved.at) > MAX_AGE_MS || !isRecord(saved.data)) return null;
  const names = Object.keys(saved.data);
  if (names.length === 0) return null;
  const { data } = saved;
  const isWhole = names.every((name) => name in SHAPES && SHAPES[name as ResourceName](data[name]));
  return isWhole ? data : null;
}

/**
 * Call once, before the first render. True when the store now holds what the previous page
 * showed, so this page can show at once.
 */
export function resumeData(): boolean {
  isShown = false;
  window.addEventListener('pagehide', write);
  const data = dataFrom(takeOut());
  if (!data) return false;
  useDataStore.getState().fill(data);
  return true;
}

/** The page is on screen, so a reload should bring it back as it is. */
export function notePageShown(): void {
  isShown = true;
}

/** The data may be what broke the page, so a reload must not bring it back. */
export function dropHandoff(): void {
  isShown = false;
}
