/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 *
 * Shapes returned by the Valence API under /v1.
 */

export type SourceKind = 'playlist' | 'album' | 'station';
export type RepeatMode = 'queue' | 'track' | 'off';
export type StopFirst = 'never' | 'outside-bluos' | 'always';
export type GroupState = 'right' | 'wrong' | 'fallback' | 'fixed' | 'down';
export type ActionKind = 'stop-all' | 'break-all' | 'add-rooms' | 'remove-rooms';

export interface SourceRef {
  kind: SourceKind;
  id: string;
}

export interface Scene {
  id: string;
  name: string;
  group: string;
  source: SourceRef;
  source_name: string;
  source_image: string;
  shuffle: boolean;
  repeat: RepeatMode;
  stop_first: StopFirst;
  healthy: boolean;
  problems: string[];
  /** This source was found, or every list of its kind was read to the end. */
  catalog_loaded: boolean;
}

export type MemberRole = 'leads' | 'follows' | 'elsewhere' | 'alone' | 'down';

/** What one room of a group is doing right now. */
export interface MemberReport {
  name: string;
  role: MemberRole;
  detail: string;
}

/** The API also has the player's state, such as "pause". */
export interface NowPlaying {
  title: string;
  subtitle: string;
  service: string;
  /** An https address, or "". */
  image: string;
}

export interface GroupReport {
  key: string;
  state: GroupState;
  /** The room that leads now, or "" while the rooms are not grouped. */
  leader: string;
  /** The room that the next scene makes the leader, or "" when none can lead. */
  next_leader: string;
  playing: boolean;
  rooms: string[];
  /** The configured leaders, in order. Empty means the first room that answers leads. */
  leaders: string[];
  extra_rooms: string[];
  down: string[];
  detail: string;
  members: MemberReport[];
  now_playing: NowPlaying | null;
}

export interface SceneCheck {
  /** Whether the scene would play. */
  ok: boolean;
  problems: string[];
  /** Rooms that the scene would leave out. */
  notes: string[];
  group: GroupReport;
}

/** The API also has the address, the model, and when the player was last seen. */
export interface Room {
  name: string;
  missing: boolean;
}

export interface RoomList {
  rooms: Room[];
}

/** The API also has the Apple Music list that the source is in. */
export interface Source {
  kind: SourceKind;
  id: string;
  name: string;
  /** What Apple Music says about it: a description, an artist, or "Live Station". */
  subtitle: string;
  image: string;
}

export interface SourceList {
  sources: Source[];
  /** Sections that could not be read. Their rows are from an earlier read. */
  failed_sections: string[];
  /** Sections with more pages than Valence reads. */
  cut_sections: string[];
  /** False when there was no player to ask. */
  has_players: boolean;
}

export interface Action {
  id: string;
  name: string;
  do: ActionKind;
  group?: string;
  rooms?: string[];
}

export interface ConfigGroup {
  key: string;
  leaders: string[];
  rooms: string[];
}

export interface ConfigScene {
  id: string;
  name: string;
  group: string;
  source: SourceRef;
  shuffle: boolean;
  repeat: RepeatMode;
  stop_first: StopFirst;
}

/** The config file as Valence loaded it. */
export interface Config {
  groups: ConfigGroup[];
  scenes: ConfigScene[];
  actions: Action[];
}

export interface Run {
  kind: 'scene' | 'action' | 'try';
  target_id: string;
  name: string;
  request_id: string;
  started_at: string;
  ok: boolean;
  message: string;
  leader: string;
  steps: string[];
  down: string[];
  /** Rooms that answered and did not join the group. */
  left_out: string[];
  duration_ms: number;
  /** Set when ``kind`` is ``try``, so Run again can repeat that source. Otherwise "". */
  group: string;
  source_kind: SourceKind | '';
}

export interface Health {
  version: string;
}
