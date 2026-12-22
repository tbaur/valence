/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import type { Source } from '@/api/types';
import { yamlScalar } from '@/lib/configYaml';

/** The name that every scene and action Shortcut runs. It must match exactly. */
export const SHARED_SHORTCUT = 'Valence: Capture Notification';

/** The URL a Shortcut POSTs to for a scene. */
export function sceneLink(origin: string, sceneId: string): string {
  return `${origin}/v1/play/${sceneId}`;
}

/** The URL a Shortcut POSTs to for an action. */
export function actionLink(origin: string, actionId: string): string {
  return `${origin}/v1/actions/${actionId}`;
}

/** True for the names a computer has for itself. A link with one of them fails on a phone. */
export function isLoopback(hostname: string): boolean {
  return (
    hostname === 'localhost' ||
    hostname.endsWith('.localhost') ||
    hostname === '[::1]' ||
    /^127(\.\d{1,3}){3}$/.test(hostname)
  );
}

/** The longest scene name that the config accepts. */
const MAX_SCENE_NAME = 80;

/** A scene block ready to paste under `scenes:` in the config. */
export function sceneYaml(sceneId: string, source: Source, group: string): string {
  // Counted in whole characters, as the config does. Half an emoji is not valid YAML.
  const name = Array.from(source.name).slice(0, MAX_SCENE_NAME).join('').trim();
  const lines = [
    `  ${sceneId}:`,
    `    name: ${JSON.stringify(name)}`,
    `    group: ${yamlScalar(group)}`,
    `    source: { kind: ${source.kind}, id: ${yamlScalar(source.id)} }`,
  ];
  // Album defaults differ from a playlist. Write them so the pasted scene shows them.
  if (source.kind === 'album') {
    lines.push('    shuffle: false', '    repeat: off');
  }
  lines.push('');
  return lines.join('\n');
}
