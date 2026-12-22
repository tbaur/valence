/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import type { ResourceName, Resources, Slot } from '@/store/dataStore';

/** What an empty list says: that it is loading, why it could not be read, or that it is empty. */
export function emptyText(slot: Slot<Resources[ResourceName]>, whenEmpty: string): string {
  if (slot.data !== undefined) return whenEmpty;
  return slot.error ?? 'Loading…';
}
