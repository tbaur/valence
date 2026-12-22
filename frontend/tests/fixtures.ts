/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import type { Mock } from 'vitest';
import type {
  Action,
  Config,
  GroupReport,
  RoomList,
  Run,
  Scene,
  Source,
  SourceList,
} from '@/api/types';

export const SCENE: Scene = {
  id: 'k7m2q9xw',
  name: 'Winter Mix',
  group: 'house',
  source: { kind: 'playlist', id: 'p.AAAAAAAAAA1' },
  source_name: 'Playlist A',
  source_image: 'https://example.com/a.jpg',
  shuffle: true,
  repeat: 'queue',
  stop_first: 'never',
  healthy: true,
  problems: [],
  catalog_loaded: true,
};

export const BROKEN_SCENE: Scene = {
  ...SCENE,
  id: 'g5h6j7k8',
  name: 'Gone',
  source: { kind: 'playlist', id: 'p.ZZZZZZZZZZ9' },
  source_name: '',
  source_image: '',
  healthy: false,
  problems: ['The playlist p.ZZZZZZZZZZ9 is not in the library.'],
};

export const GROUP: GroupReport = {
  key: 'house',
  state: 'fallback',
  leader: 'Zone Two',
  next_leader: 'Zone Two',
  playing: true,
  rooms: ['Zone One', 'Zone Two', 'Zone Three'],
  leaders: ['Zone One'],
  extra_rooms: ['Zone Five'],
  down: ['Zone One'],
  detail: 'Zone One is not working, so Zone Two leads',
  members: [
    { name: 'Zone One', role: 'down', detail: 'Not answering' },
    {
      name: 'Zone Two',
      role: 'leads',
      detail: 'Leads the group',
    },
    {
      name: 'Zone Three',
      role: 'elsewhere',
      detail: 'Follows Zone Six',
    },
    {
      name: 'Zone Five',
      role: 'follows',
      detail: 'Follows Zone Two',
    },
  ],
  now_playing: {
    title: 'Station One',
    subtitle: 'Artist A',
    service: 'AppleMusic',
    image: 'https://example.com/art.jpg',
  },
};

export const ROOMS: RoomList = {
  rooms: [
    {
      name: 'Zone One',
      missing: true,
    },
    {
      name: 'Zone Six',
      missing: false,
    },
  ],
};

export const PLAYLIST: Source = {
  kind: 'playlist',
  id: 'p.AAAAAAAAAA1',
  name: 'Playlist A',
  subtitle: '',
  image: '',
};

export const SOURCES: SourceList = {
  sources: [
    PLAYLIST,
    {
      kind: 'album',
      id: 'l.0000001',
      name: 'Album One',
      subtitle: 'Artist A',
      image: '',
    },
    {
      kind: 'station',
      id: 'ra.1000000001',
      name: 'Station One',
      subtitle: '',
      image: '',
    },
  ],
  failed_sections: [],
  cut_sections: [],
  has_players: true,
};

export const ACTIONS: Action[] = [
  { id: 's2t3p4q5', name: 'Stop all', do: 'stop-all' },
  {
    id: 'a2d3z4f5',
    name: 'Add Zone Five',
    do: 'add-rooms',
    group: 'house',
    rooms: ['Zone Five'],
  },
];

export const RUNS: Run[] = [
  {
    kind: 'scene',
    target_id: 'k7m2q9xw',
    name: 'Winter Mix',
    request_id: 'abc123',
    started_at: '2026-01-01T00:00:00+00:00',
    ok: false,
    message: 'Winter Mix did not start playing.',
    leader: '',
    steps: ['Zone One did not start playing'],
    down: ['Zone Four'],
    left_out: ['Zone Three'],
    duration_ms: 5400,
    group: '',
    source_kind: '',
  },
];

export const CONFIG: Config = {
  groups: [{ key: GROUP.key, leaders: GROUP.leaders, rooms: GROUP.rooms }],
  scenes: [SCENE, BROKEN_SCENE].map(({ id, name, group, source, shuffle, repeat, stop_first }) => ({
    id,
    name,
    group,
    source,
    shuffle,
    repeat,
    stop_first,
  })),
  actions: ACTIONS,
};

/** What Valence answers to every read that a page makes. */
export const ROUTES = {
  '/v1/scenes': [SCENE, BROKEN_SCENE],
  '/v1/groups': [GROUP],
  '/v1/rooms': ROOMS,
  '/v1/sources': SOURCES,
  '/v1/actions': ACTIONS,
  '/v1/runs': RUNS,
  '/v1/config': CONFIG,
  '/v1/healthz': { status: 'ok', version: '1.0.0' },
};

/** The API client always passes the address as text. */
export type FetchStub = Mock<(input: string, init?: RequestInit) => Promise<Response>>;

/** A fetch stub that answers JSON by path. Unknown paths get a 404 with a message. */
export function stubFetch(routes: Record<string, unknown>): FetchStub {
  const fake: FetchStub = vi.fn((input) => {
    const url = new URL(input, 'http://valence.test');
    const key = url.pathname + url.search;
    const body = key in routes ? routes[key] : routes[url.pathname];
    if (body === undefined) {
      return Promise.resolve(
        new Response(JSON.stringify({ message: 'Not here.' }), { status: 404 }),
      );
    }
    return Promise.resolve(
      new Response(JSON.stringify(body), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      }),
    );
  });
  vi.stubGlobal('fetch', fake);
  return fake;
}
