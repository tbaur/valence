/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { create } from 'zustand';
import { api, ApiError } from '@/api/client';
import type {
  Action,
  Config,
  GroupReport,
  Health,
  RoomList,
  Run,
  Scene,
  SourceList,
} from '@/api/types';

/** What each page reads. Kept across page changes so switching tabs shows the last read at once. */
export interface Resources {
  scenes: Scene[];
  groups: GroupReport[];
  rooms: RoomList;
  sources: SourceList;
  actions: Action[];
  runs: Run[];
  config: Config;
  health: Health;
}

export type ResourceName = keyof Resources;

export interface Slot<T> {
  data?: T;
  error?: string;
  isLoading: boolean;
}

type Slots = { [K in ResourceName]: Slot<Resources[K]> };
type Loaders = { [K in ResourceName]: () => Promise<Resources[K]> };

interface DataState {
  slots: Slots;
  /** Put in what an earlier page read, before this page reads it again. */
  fill: (data: Partial<Resources>) => void;
  load: <K extends ResourceName>(name: K, fetcher?: () => Promise<Resources[K]>) => Promise<void>;
  /** Read again what a tap changes, on every page that shows it. */
  reloadLive: () => void;
}

const LOADERS: Loaders = {
  scenes: api.scenes,
  groups: api.groups,
  rooms: api.rooms,
  sources: api.sources,
  actions: api.actions,
  runs: api.runs,
  config: api.config,
  health: api.health,
};

function emptySlots(): Slots {
  return {
    scenes: { isLoading: false },
    groups: { isLoading: false },
    rooms: { isLoading: false },
    sources: { isLoading: false },
    actions: { isLoading: false },
    runs: { isLoading: false },
    config: { isLoading: false },
    health: { isLoading: false },
  };
}

/** True while something the page asked for has not answered for the first time. */
export function isWaiting(slots: Slots): boolean {
  return Object.values(slots).some((slot) => slot.isLoading && slot.data === undefined);
}

function messageOf(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Something went wrong.';
}

// Plain reads in flight, so the sidebar and a page that mount together share one read.
const inFlight = new Map<ResourceName, Promise<void>>();
// The number of the newest read that was started, and of the newest one that is on the page.
const started = new Map<ResourceName, number>();
const shown = new Map<ResourceName, number>();
/** What a tap changes: what the players do, and the list of taps. */
const LIVE = ['groups', 'runs'] as const;

export const useDataStore = create<DataState>((set, get) => {
  const patch = <K extends ResourceName>(name: K, change: Partial<Slot<Resources[K]>>) => {
    set((state) => ({
      slots: { ...state.slots, [name]: { ...state.slots[name], ...change } },
    }));
  };

  const run = async <K extends ResourceName>(name: K, fetcher: () => Promise<Resources[K]>) => {
    const turn = (started.get(name) ?? 0) + 1;
    started.set(name, turn);
    /** An answer that comes after a newer one is old news. */
    const show = (change: Partial<Slot<Resources[K]>>) => {
      if (turn < (shown.get(name) ?? 0)) return;
      shown.set(name, turn);
      patch(name, { ...change, isLoading: turn < (started.get(name) ?? 0) });
    };
    patch(name, { isLoading: true });
    try {
      show({ data: await fetcher(), error: undefined });
    } catch (error) {
      show({ error: messageOf(error) });
    }
  };

  return {
    slots: emptySlots(),
    fill: (data) => {
      set((state) => ({
        slots: Object.fromEntries(
          Object.entries(state.slots).map(([name, slot]) => [
            name,
            name in data ? { ...slot, data: data[name as ResourceName] } : slot,
          ]),
        ) as Slots,
      }));
    },
    load: (name, fetcher) => {
      if (fetcher) return run(name, fetcher);
      const pending = inFlight.get(name);
      if (pending) return pending;
      const read = run(name, LOADERS[name]).finally(() => inFlight.delete(name));
      inFlight.set(name, read);
      return read;
    },
    reloadLive: () => {
      for (const name of LIVE) {
        const { data, error } = get().slots[name];
        // A new read, because one that is under way may have asked before the change.
        if (data !== undefined || error !== undefined) void get().load(name, LOADERS[name]);
      }
    },
  };
});

export function resetDataStore(): void {
  inFlight.clear();
  started.clear();
  shown.clear();
  useDataStore.setState({ slots: emptySlots() });
}
