/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { create } from 'zustand';

interface AnnouncerState {
  message: string;
  announce: (message: string) => void;
}

/** What a screen reader should say about something that only changed how a button looks. */
export const useAnnouncer = create<AnnouncerState>((set) => ({
  message: '',
  announce: (message) => {
    set((state) => ({
      // A screen reader stays silent when the text is the same, so add a trailing space.
      message: state.message === message ? `${message} ` : message,
    }));
  },
}));
