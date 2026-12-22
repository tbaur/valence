/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 *
 * Checks that an answer has the fields the pages use. After an upgrade, a page that was open
 * before can meet a new shape, and a missing list would otherwise break the page.
 */

import type {
  Action,
  Config,
  GroupReport,
  Health,
  RoomList,
  Run,
  Scene,
  SceneCheck,
  SourceList,
} from '@/api/types';

type Guard<T> = (value: unknown) => value is T;
type FieldKind = 'string' | 'boolean' | 'number' | 'list' | 'object';

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isKind(value: unknown, kind: FieldKind): boolean {
  if (kind === 'list') return Array.isArray(value);
  if (kind === 'object') return isRecord(value);
  return typeof value === kind;
}

function withFields<T>(fields: Record<string, FieldKind>): Guard<T> {
  return (value): value is T =>
    isRecord(value) && Object.entries(fields).every(([name, kind]) => isKind(value[name], kind));
}

function listOf<T>(isItem: Guard<T>): Guard<T[]> {
  return (value): value is T[] => Array.isArray(value) && value.every(isItem);
}

const hasGroupFields = withFields<GroupReport>({
  key: 'string',
  state: 'string',
  leader: 'string',
  next_leader: 'string',
  playing: 'boolean',
  rooms: 'list',
  leaders: 'list',
  extra_rooms: 'list',
  down: 'list',
  members: 'list',
  detail: 'string',
});
const isMember = withFields<GroupReport['members'][number]>({
  name: 'string',
  role: 'string',
  detail: 'string',
});
const isNowPlaying = withFields<NonNullable<GroupReport['now_playing']>>({
  title: 'string',
  subtitle: 'string',
  service: 'string',
  image: 'string',
});
const isGroup: Guard<GroupReport> = (value): value is GroupReport =>
  hasGroupFields(value) &&
  value.members.every(isMember) &&
  (value.now_playing === null || isNowPlaying(value.now_playing));
const isRoomList = withFields<RoomList>({ rooms: 'list' });
const isRoom = withFields<RoomList['rooms'][number]>({ name: 'string', missing: 'boolean' });
const isSourceList = withFields<SourceList>({
  sources: 'list',
  failed_sections: 'list',
  cut_sections: 'list',
  has_players: 'boolean',
});
const isSource = withFields<SourceList['sources'][number]>({
  kind: 'string',
  id: 'string',
  name: 'string',
  subtitle: 'string',
});
const isAction = withFields<Action>({ id: 'string', name: 'string', do: 'string' });
const isConfigGroup = withFields<Config['groups'][number]>({
  key: 'string',
  leaders: 'list',
  rooms: 'list',
});
const isConfigScene = withFields<Config['scenes'][number]>({
  id: 'string',
  name: 'string',
  group: 'string',
  source: 'object',
});
const hasConfigFields = withFields<Config>({ groups: 'list', scenes: 'list', actions: 'list' });
const isConfig: Guard<Config> = (value): value is Config =>
  hasConfigFields(value) &&
  value.groups.every(isConfigGroup) &&
  value.scenes.every(isConfigScene) &&
  value.actions.every(isAction);

export const isRun = withFields<Run>({
  kind: 'string',
  target_id: 'string',
  name: 'string',
  request_id: 'string',
  steps: 'list',
  down: 'list',
  left_out: 'list',
  group: 'string',
  source_kind: 'string',
});

/** One check for each list that the pages keep. */
export const SHAPES = {
  scenes: listOf(
    withFields<Scene>({
      id: 'string',
      name: 'string',
      group: 'string',
      source: 'object',
      problems: 'list',
      healthy: 'boolean',
    }),
  ),
  groups: listOf(isGroup),
  rooms: (value: unknown): value is RoomList => isRoomList(value) && value.rooms.every(isRoom),
  sources: (value: unknown): value is SourceList =>
    isSourceList(value) && value.sources.every(isSource),
  actions: listOf(isAction),
  runs: listOf(isRun),
  config: isConfig,
  health: withFields<Health>({ version: 'string' }),
};

const hasCheckFields = withFields<SceneCheck>({ ok: 'boolean', problems: 'list', notes: 'list' });
export const isSceneCheck: Guard<SceneCheck> = (value): value is SceneCheck =>
  hasCheckFields(value) && isGroup(value.group);
