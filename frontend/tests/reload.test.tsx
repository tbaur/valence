/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { useLayoutEffect, type ReactNode } from 'react';
import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import { flushSync } from 'react-dom';
import { MemoryRouter } from 'react-router';
import { App } from '@/App';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { resetDataStore, useDataStore } from '@/store/dataStore';
import { resumeData } from '@/store/reloadHandoff';
import { ROUTES, stubFetch } from './fixtures';

const KEY = 'valence.reload';
/** Each page, and one text that only the finished page has. */
const PAGES = [
  ['/groups/house', 'Zone Six'],
  ['/scenes/k7m2q9xw', 'Shuffle'],
  ['/playlists', 'Gone'],
  ['/actions', 'Stop all'],
  ['/sources', 'Album One'],
  ['/activity', 'Winter Mix did not start playing.'],
  ['/config', 'Scenes that need attention'],
  ['/shortcuts', 'Run it'],
] as const;
const UNFINISHED = /Loading…|Reading…|Finding…|No scenes play|has not run yet/;

function app(path: string, resumed = false) {
  return (
    <MemoryRouter initialEntries={[path]}>
      <App resumed={resumed} />
    </MemoryRouter>
  );
}

/** What a person sees: the text, or nothing while the page is held back. */
function shown(): string {
  const shell = document.querySelector<HTMLElement>('.shell');
  if (!shell || shell.style.visibility === 'hidden') return '';
  return document.body.textContent.replace(/\s+/g, ' ').trim();
}

/** Open a page and return every distinct text it showed until it went quiet. */
async function statesWhileOpening(path: string): Promise<string[]> {
  const seen: string[] = [];
  const observer = new MutationObserver(() => {
    const text = shown();
    if (text && text !== seen.at(-1)) seen.push(text);
  });
  observer.observe(document.body, {
    attributes: true,
    characterData: true,
    childList: true,
    subtree: true,
  });
  render(app(path));
  await waitFor(() => {
    expect(shown()).not.toBe('');
  });
  await act(() => new Promise((resolve) => setTimeout(resolve, 30)));
  observer.disconnect();
  return seen;
}

/** The page goes away and its tab opens a new one. Returns what the new page resumes with. */
function reload(afterMs = 100): boolean {
  window.dispatchEvent(new Event('pagehide'));
  cleanup();
  resetDataStore();
  vi.setSystemTime(Date.now() + afterMs);
  return resumeData();
}

async function openPage(path: string): Promise<void> {
  resumeData();
  render(app(path));
  await waitFor(() => {
    expect(shown()).not.toBe('');
  });
}

/** Render as main.tsx does. What is on screen when this returns is the first frame. */
function firstFrame(path: string, resumed: boolean): string {
  const view = render(<div />);
  flushSync(() => {
    view.rerender(app(path, resumed));
  });
  return shown();
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'], now: 1_700_000_000_000 });
  window.sessionStorage.clear();
  resetDataStore();
  stubFetch(ROUTES);
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('opening a page', () => {
  it.each(PAGES)('shows %s finished, with nothing that fills in later', async (path, finished) => {
    const states = await statesWhileOpening(path);
    expect(states).toHaveLength(1);
    expect(screen.getAllByText(finished, { exact: false }).length).toBeGreaterThan(0);
    expect(states[0]).not.toMatch(UNFINISHED);
    expect(states[0]).toContain('Valence v1.0.0');
    expect(states[0]).toContain('Playlists2');
  });

  it('goes from the home address to the first group without a page in between', async () => {
    const states = await statesWhileOpening('/');
    expect(states).toHaveLength(1);
    expect(states[0]).toContain('Other players');
  });

  it('does not wait for a slow read for more than half a second', async () => {
    vi.useRealTimers();
    vi.useFakeTimers();
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(new Promise(() => undefined)));
    render(app('/groups/house'));
    await act(() => vi.advanceTimersByTimeAsync(499));
    expect(shown()).toBe('');
    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(shown()).toContain('Loading…');
  });
});

describe('reloading a page', () => {
  it.each(PAGES)('shows %s in the first frame, before Valence answers', async (path) => {
    await openPage(path);
    const before = shown();
    const resumed = reload();
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(new Promise(() => undefined)));
    expect(resumed).toBe(true);
    expect(firstFrame(path, resumed)).toBe(before);
    // The new reads are on their way, and nothing on the page says so.
    await act(() => new Promise((resolve) => setTimeout(resolve, 5)));
    expect(shown()).toBe(before);
    expect(fetch).toHaveBeenCalledWith('/v1/groups', expect.anything());
  });

  it('can bring the page back from the moment it is on screen', () => {
    resumeData();
    let resumed: boolean | undefined;
    useDataStore.getState().fill({ health: { version: '1.0.0' } });
    /** Runs in the same step that puts the page on screen, after its children. */
    function ReloadAtOnce({ children }: { children: ReactNode }) {
      useLayoutEffect(() => {
        window.dispatchEvent(new Event('pagehide'));
        resumed = window.sessionStorage.getItem(KEY) !== null;
      }, []);
      return children;
    }
    flushSync(() => {
      render(<ReloadAtOnce>{app('/playlists', true)}</ReloadAtOnce>);
    });
    expect(resumed).toBe(true);
  });

  it('keeps the page through several quick reloads', async () => {
    await openPage('/groups/house');
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(new Promise(() => undefined)));
    for (let count = 0; count < 3; count += 1) {
      const resumed = reload();
      expect(resumed).toBe(true);
      expect(firstFrame('/groups/house', resumed)).toContain('Other players');
    }
  });

  it('keeps what is on screen while one read is still slow', async () => {
    vi.useRealTimers();
    vi.useFakeTimers({ now: 1_700_000_000_000 });
    const answered = stubFetch(ROUTES);
    vi.stubGlobal('fetch', (input: string, init?: RequestInit) =>
      input === '/v1/groups' ? new Promise(() => undefined) : answered(input, init),
    );
    resumeData();
    render(app('/playlists'));
    await act(() => vi.advanceTimersByTimeAsync(500));
    const before = shown();
    expect(before).toContain('Playlists2');
    const resumed = reload();
    expect(resumed).toBe(true);
    expect(firstFrame('/playlists', resumed)).toBe(before);
  });

  it('reads the data once and leaves nothing behind', async () => {
    await openPage('/groups/house');
    reload();
    expect(window.sessionStorage.getItem(KEY)).toBeNull();
  });
});

describe('what a reload does not reuse', () => {
  it('hands over nothing when nothing was read', async () => {
    vi.useRealTimers();
    vi.useFakeTimers({ now: 1_700_000_000_000 });
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(new Promise(() => undefined)));
    resumeData();
    render(app('/groups/house'));
    await act(() => vi.advanceTimersByTimeAsync(500));
    expect(shown()).toContain('Loading…');
    expect(reload()).toBe(false);
  });

  it('hands over nothing from a page that never finished opening', () => {
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(new Promise(() => undefined)));
    resumeData();
    render(app('/groups/house'));
    expect(reload()).toBe(false);
  });

  it('ignores data from a tab that came back later', async () => {
    await openPage('/groups/house');
    expect(reload(10_001)).toBe(false);
    expect(useDataStore.getState().slots.groups.data).toBeUndefined();
  });

  it('starts from Valence after a page failed to render', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    await openPage('/groups/house');
    const Broken = () => {
      throw new Error('bad data');
    };
    render(
      <ErrorBoundary>
        <Broken />
      </ErrorBoundary>,
    );
    expect(reload()).toBe(false);
  });

  it.each([
    ['another build', { build: 'other' }],
    ['a time in the future', { at: 1_700_000_060_000 }],
    ['no time', { at: 'now' }],
    ['no data', { data: null }],
  ])('ignores %s', async (_name, change) => {
    await openPage('/groups/house');
    window.dispatchEvent(new Event('pagehide'));
    const saved = JSON.parse(window.sessionStorage.getItem(KEY) ?? '{}') as object;
    window.sessionStorage.setItem(KEY, JSON.stringify({ ...saved, ...change }));
    resetDataStore();
    expect(resumeData()).toBe(false);
  });

  it('leaves out a part of another shape', async () => {
    await openPage('/groups/house');
    window.dispatchEvent(new Event('pagehide'));
    const saved = JSON.parse(window.sessionStorage.getItem(KEY) ?? '{}') as { data: object };
    const data = { ...saved.data, groups: [{ name: 'no key' }], rooms: 'none' };
    window.sessionStorage.setItem(KEY, JSON.stringify({ ...saved, data }));
    resetDataStore();
    expect(resumeData()).toBe(false);
    expect(useDataStore.getState().slots.scenes.data).toBeUndefined();
  });

  it('opens normally when storage is broken or turned off', async () => {
    window.sessionStorage.setItem(KEY, '{not json');
    expect(resumeData()).toBe(false);
    await openPage('/groups/house');
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('full', 'QuotaExceededError');
    });
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new DOMException('denied', 'SecurityError');
    });
    expect(() => window.dispatchEvent(new Event('pagehide'))).not.toThrow();
    expect(resumeData()).toBe(false);
  });
});
