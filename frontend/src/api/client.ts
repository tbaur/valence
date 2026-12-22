/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { isRun, isSceneCheck, SHAPES } from '@/api/shapes';
import type { Run } from '@/api/types';

const REQUEST_TIMEOUT_MS = 30_000;
/** Longer than the server's library read and its longest run deadline together, 20 s and 120 s,
 * so the server's own message arrives. */
const PLAY_TIMEOUT_MS = 150_000;

/** A failed API call. ``message`` is safe to show. */
export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

type Guard<T> = (value: unknown) => value is T;

async function get<T>(path: string, isShape: Guard<T>): Promise<T> {
  return request(path, 'GET', REQUEST_TIMEOUT_MS, isShape);
}

/** Work that a player or Apple Music has to do for a page. */
async function ask<T>(path: string, isShape: Guard<T>): Promise<T> {
  return request(path, 'POST', REQUEST_TIMEOUT_MS, isShape);
}

/** A tap, the same as its Shortcut sends. */
async function tap(path: string): Promise<Run> {
  return request(path, 'POST', PLAY_TIMEOUT_MS, isRun);
}

async function request<T>(
  path: string,
  method: 'GET' | 'POST',
  timeoutMs: number,
  isShape: Guard<T>,
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers: { accept: 'application/json' },
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch {
    throw new ApiError(0, 'Valence did not answer.');
  }
  if (!response.ok) {
    throw new ApiError(response.status, await errorMessage(response));
  }
  let body: unknown;
  try {
    body = await response.json();
  } catch {
    // Such as the sign-in page of a proxy.
    throw new ApiError(0, 'Something other than Valence answered.');
  }
  if (!isShape(body)) {
    throw new ApiError(0, 'Valence was updated. Reload this page.');
  }
  return body;
}

async function errorMessage(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { message?: unknown };
    if (typeof body.message === 'string' && body.message) return body.message;
  } catch {
    // Not JSON. Fall through to the status line.
  }
  return `Valence answered ${response.status}.`;
}

const part = encodeURIComponent;

export const api = {
  scenes: () => get('/v1/scenes', SHAPES.scenes),
  checkScene: (id: string) => ask(`/v1/scenes/${part(id)}/check`, isSceneCheck),
  groups: () => get('/v1/groups', SHAPES.groups),
  rooms: () => get('/v1/rooms', SHAPES.rooms),
  scanRooms: () => ask('/v1/rooms/scan', SHAPES.rooms),
  sources: () => get('/v1/sources', SHAPES.sources),
  refreshSources: () => ask('/v1/sources/refresh', SHAPES.sources),
  playScene: (id: string) => tap(`/v1/play/${part(id)}`),
  runAction: (id: string) => tap(`/v1/actions/${part(id)}`),
  /** Play a listed source in a group, before it is a scene. */
  trySource: (kind: string, id: string, group: string) =>
    tap(`/v1/try/${part(kind)}/${part(id)}?group=${part(group)}`),
  actions: () => get('/v1/actions', SHAPES.actions),
  runs: () => get('/v1/runs', SHAPES.runs),
  config: () => get('/v1/config', SHAPES.config),
  health: () => get('/v1/healthz', SHAPES.health),
};

/** Run a past tap again. A scene plays, an action runs, and a Sources play repeats. */
export function replayRun(run: Run): Promise<Run> {
  if (run.kind === 'action') return api.runAction(run.target_id);
  if (run.kind === 'try') return api.trySource(run.source_kind, run.target_id, run.group);
  return api.playScene(run.target_id);
}
