/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import type { ActionKind, RepeatMode, Scene, StopFirst } from '@/api/types';

/** "8:08 pm" on the same calendar day, or "Nov 8, 8:08 pm" on any other day. */
export function activityWhen(iso: string, now: number = Date.now(), timeZone?: string): string {
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return 'unknown';
  const clock = clockTime(then, timeZone);
  if (sameCalendarDay(then, now, timeZone)) return clock;
  return `${monthDay(then, now, timeZone)}, ${clock}`;
}

/** "8:08 pm (Latency: 3.2 sec)". */
export function activityLine(
  iso: string,
  durationMs: number,
  now: number = Date.now(),
  timeZone?: string,
): string {
  return `${activityWhen(iso, now, timeZone)} (Latency: ${latencyLabel(durationMs)})`;
}

/** One decimal of seconds, as in "3.2 sec". */
export function latencyLabel(ms: number): string {
  return `${(Math.max(0, ms) / 1000).toFixed(1)} sec`;
}

function clockTime(then: number, timeZone?: string): string {
  const formatted = new Intl.DateTimeFormat('en-US', {
    hour: 'numeric',
    minute: '2-digit',
    hour12: true,
    ...(timeZone ? { timeZone } : {}),
  }).format(new Date(then));
  return formatted.replace(
    /[\u202f\u00a0 ]([AP]M)$/i,
    (_, half: string) => ` ${half.toLowerCase()}`,
  );
}

function monthDay(then: number, now: number, timeZone?: string): string {
  const zone = timeZone ? { timeZone } : {};
  const withYear = yearIn(then, timeZone) !== yearIn(now, timeZone);
  return new Intl.DateTimeFormat('en-US', {
    month: 'short',
    day: 'numeric',
    ...(withYear ? { year: 'numeric' as const } : {}),
    ...zone,
  }).format(new Date(then));
}

function sameCalendarDay(then: number, now: number, timeZone?: string): boolean {
  const a = calendarDay(then, timeZone);
  const b = calendarDay(now, timeZone);
  return a.year === b.year && a.month === b.month && a.day === b.day;
}

function calendarDay(
  instant: number,
  timeZone?: string,
): { year: string; month: string; day: string } {
  const parts = new Intl.DateTimeFormat('en-US', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    ...(timeZone ? { timeZone } : {}),
  }).formatToParts(new Date(instant));
  const value = (type: Intl.DateTimeFormatPartTypes): string =>
    parts.find((part) => part.type === type)?.value ?? '';
  return { year: value('year'), month: value('month'), day: value('day') };
}

function yearIn(then: number, timeZone?: string): string {
  return calendarDay(then, timeZone).year;
}

/** A config key such as "group-two" as a title: "Group two". */
export function groupTitle(key: string): string {
  const words = key.replace(/-/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
}

const SECTIONS: Record<string, string> = {
  library: 'your library',
  'made-for-you': 'Made for You',
  featured: 'featured radio',
  recent: 'recent radio',
  recommended: 'recommended radio',
  'recently-added': 'Recently Added',
};

/** An Apple Music list in words, for a message about it. */
export function sectionLabel(category: string): string {
  return SECTIONS[category] ?? category.replace(/-/g, ' ');
}

/** For music that plays without a title, such as from an input. */
export const UNKNOWN_TITLE = 'Unknown title';

const ACTIONS: Record<ActionKind, string> = {
  'stop-all': 'Ungroups every player that Valence knows and stops all of them.',
  'break-all': 'Ungroups every player that Valence knows and stops the secondaries it frees.',
  'add-rooms': 'Adds players to the group until stop all, break all, or a remove action.',
  'remove-rooms': 'Takes players out of the group and stops them.',
};

export function actionSummary(kind: ActionKind): string {
  return ACTIONS[kind];
}

const REPEATS: Record<RepeatMode, string> = {
  queue: 'The whole queue',
  track: 'One track',
  off: 'Off',
};

export function repeatLabel(repeat: RepeatMode): string {
  return REPEATS[repeat];
}

const STOP_FIRST: Record<StopFirst, string> = {
  never: 'Never',
  'outside-bluos': 'Players on AirPlay, Roon, or an input',
  always: 'Always',
};

export function stopFirstLabel(stopFirst: StopFirst): string {
  return STOP_FIRST[stopFirst];
}

/** Shuffle, repeat, and stop settings in one short line. */
export function sceneSettings(scene: Scene): string {
  const parts: string[] = [];
  if (scene.source.kind === 'station') {
    parts.push('Station');
  } else {
    parts.push(scene.shuffle ? 'Shuffle' : 'In order');
    parts.push(scene.repeat === 'off' ? 'No repeat' : `Repeat ${scene.repeat}`);
  }
  if (scene.stop_first === 'always') parts.push('Stops players first');
  if (scene.stop_first === 'outside-bluos') parts.push('Stops AirPlay and inputs first');
  return parts.join(' · ');
}
