/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { useCallback, useEffect, useState } from 'react';
import { useDataStore, type ResourceName, type Resources, type Slot } from '@/store/dataStore';

type Fetcher<K extends ResourceName> = () => Promise<Resources[K]>;

interface Resource<K extends ResourceName> extends Slot<Resources[K]> {
  /** Read again without saying so on the page. */
  reload: (fetcher?: Fetcher<K>) => Promise<void>;
  /** Read again because someone asked. ``isRefreshing`` is true until it is done. */
  refresh: (fetcher?: Fetcher<K>) => Promise<void>;
  isRefreshing: boolean;
}

/** Read a resource on mount, and hand back a refresh for buttons. */
export function useResource<K extends ResourceName>(name: K): Resource<K> {
  const slot = useDataStore((state) => state.slots[name]) as Slot<Resources[K]>;
  const load = useDataStore((state) => state.load);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const reload = useCallback((fetcher?: Fetcher<K>) => load(name, fetcher), [load, name]);
  const refresh = useCallback(
    async (fetcher?: Fetcher<K>) => {
      setIsRefreshing(true);
      await load(name, fetcher);
      setIsRefreshing(false);
    },
    [load, name],
  );

  useEffect(() => {
    void reload();
  }, [reload]);

  return { ...slot, reload, refresh, isRefreshing };
}
