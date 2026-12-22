/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { api, ApiError } from '@/api/client';
import { CONFIG, GROUP, ROUTES, SOURCES, stubFetch } from './fixtures';

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('api client', () => {
  it('asks for JSON, and asks for work only with a POST', async () => {
    const rooms = { rooms: [] };
    const fake = stubFetch({
      '/v1/sources': SOURCES,
      '/v1/sources/refresh': SOURCES,
      '/v1/rooms': rooms,
      '/v1/rooms/scan': rooms,
    });
    await api.sources();
    await api.refreshSources();
    await api.rooms();
    await api.scanRooms();
    const calls = fake.mock.calls.map(([url, init]) => `${init?.method} ${url}`);
    expect(calls).toEqual([
      'GET /v1/sources',
      'POST /v1/sources/refresh',
      'GET /v1/rooms',
      'POST /v1/rooms/scan',
    ]);
    const init = fake.mock.calls[0]?.[1] as RequestInit;
    expect(init.headers).toEqual({ accept: 'application/json' });
    expect(init.signal).toBeInstanceOf(AbortSignal);
  });

  it('encodes scene ids', async () => {
    const fake = stubFetch({});
    await expect(api.checkScene('a/b')).rejects.toBeInstanceOf(ApiError);
    expect(String(fake.mock.calls[0]?.[0])).toBe('/v1/scenes/a%2Fb/check');
  });

  it('uses the server message when there is one', async () => {
    stubFetch({});
    await expect(api.scenes()).rejects.toMatchObject({ status: 404, message: 'Not here.' });
  });

  it('falls back to the status when the body is not JSON', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => Promise.resolve(new Response('oops', { status: 502 }))),
    );
    await expect(api.runs()).rejects.toMatchObject({
      status: 502,
      message: 'Valence answered 502.',
    });
  });

  it('says when something else answered', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => Promise.resolve(new Response('<p>Sign in</p>'))),
    );
    await expect(api.runs()).rejects.toMatchObject({
      status: 0,
      message: 'Something other than Valence answered.',
    });
  });

  it('reports a network failure', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => Promise.reject(new TypeError('Failed to fetch'))),
    );
    await expect(api.health()).rejects.toMatchObject({
      status: 0,
      message: 'Valence did not answer.',
    });
  });

  it.each([
    ['groups without members', '/v1/groups', [{ ...GROUP, members: undefined }]],
    ['groups from before the next leader', '/v1/groups', [{ ...GROUP, next_leader: undefined }]],
    ['something that is no list', '/v1/groups', { groups: [] }],
    ['a list with a gap', '/v1/groups', [null]],
    ['a member without a role', '/v1/groups', [{ ...GROUP, members: [{ name: 'Zone One' }] }]],
    ['music without a title', '/v1/groups', [{ ...GROUP, now_playing: { subtitle: 'Artist A' } }]],
  ])('asks for a reload when Valence answers with %s', async (_name, path, body) => {
    stubFetch({ [path]: body });
    await expect(api.groups()).rejects.toMatchObject({
      status: 0,
      message: 'Valence was updated. Reload this page.',
    });
  });

  it('asks for a reload when a part of the config has another shape', async () => {
    for (const part of ['groups', 'scenes', 'actions']) {
      stubFetch({ '/v1/config': { ...CONFIG, [part]: [{ id: 'k7m2q9xw' }] } });
      await expect(api.config()).rejects.toMatchObject({
        message: 'Valence was updated. Reload this page.',
      });
    }
  });

  it('accepts every shape that Valence sends', async () => {
    stubFetch(ROUTES);
    await expect(api.scenes()).resolves.toHaveLength(2);
    await expect(api.groups()).resolves.toHaveLength(1);
    await expect(api.rooms()).resolves.toHaveProperty('rooms');
    await expect(api.sources()).resolves.toHaveProperty('sources');
    await expect(api.actions()).resolves.toHaveLength(2);
    await expect(api.runs()).resolves.toHaveLength(1);
    await expect(api.config()).resolves.toHaveProperty('groups');
    await expect(api.health()).resolves.toHaveProperty('version');
  });
});

describe('How long a page waits', () => {
  it('gives a tap longer than a read', async () => {
    const limit = vi.spyOn(AbortSignal, 'timeout');
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')));
    await expect(api.groups()).rejects.toThrow('Valence did not answer.');
    await expect(api.refreshSources()).rejects.toThrow('Valence did not answer.');
    await expect(api.playScene('k7m2q9xw')).rejects.toThrow('Valence did not answer.');
    expect(limit.mock.calls).toEqual([[30_000], [30_000], [150_000]]);
    limit.mockRestore();
    vi.unstubAllGlobals();
  });
});
