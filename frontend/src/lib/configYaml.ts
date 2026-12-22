/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import type { Action, Config, ConfigGroup, ConfigScene } from '@/api/types';

const PLAIN_SCALAR = /^[A-Za-z0-9][A-Za-z0-9 ._'-]*$/;
const YAML_WORDS = /^(true|false|yes|no|on|off|y|n|null|~)$/i;
const NUMBER_LIKE = /^(0[xob][0-9a-f_]+|[0-9][0-9._e+-]*)$/i;

/** A YAML scalar, quoted only when a plain one could be misread. */
export function yamlScalar(value: string): string {
  const isPlain =
    PLAIN_SCALAR.test(value) &&
    value.trim() === value &&
    !YAML_WORDS.test(value) &&
    !NUMBER_LIKE.test(value);
  return isPlain ? value : JSON.stringify(value);
}

function flowList(values: string[]): string {
  return `[${values.map(yamlScalar).join(', ')}]`;
}

function groupBlock(group: ConfigGroup): string[] {
  const lines = [`  ${yamlScalar(group.key)}:`];
  if (group.leaders.length > 0) lines.push(`    leaders: ${flowList(group.leaders)}`);
  lines.push('    rooms:', ...group.rooms.map((room) => `      - ${yamlScalar(room)}`));
  return lines;
}

function sceneBlock(scene: ConfigScene): string[] {
  const lines = [
    `  ${yamlScalar(scene.id)}:`,
    `    name: ${yamlScalar(scene.name)}`,
    `    group: ${yamlScalar(scene.group)}`,
    `    source: { kind: ${scene.source.kind}, id: ${yamlScalar(scene.source.id)} }`,
  ];
  // Only the settings that differ from this kind's defaults, the same as a hand-written file.
  const album = scene.source.kind === 'album';
  if (scene.shuffle === album) lines.push(`    shuffle: ${scene.shuffle ? 'true' : 'false'}`);
  if (scene.repeat !== (album ? 'off' : 'queue')) lines.push(`    repeat: ${scene.repeat}`);
  if (scene.stop_first !== 'never') lines.push(`    stop_first: ${scene.stop_first}`);
  return lines;
}

function actionLine(action: Action): string {
  const parts = [`name: ${yamlScalar(action.name)}`, `do: ${action.do}`];
  if (action.group) parts.push(`group: ${yamlScalar(action.group)}`);
  if (action.rooms) parts.push(`rooms: ${flowList(action.rooms)}`);
  return `  ${yamlScalar(action.id)}: { ${parts.join(', ')} }`;
}

/** The config as Valence loaded it. Comments and key order from the file are not kept. */
export function configYaml({ groups, scenes, actions }: Config): string {
  const lines = [
    ...section('groups', groups.flatMap(groupBlock)),
    ...section('scenes', scenes.flatMap(sceneBlock)),
    ...section('actions', actions.map(actionLine)),
  ];
  return `${lines.join('\n')}\n`;
}

function section(key: string, body: string[]): string[] {
  return body.length > 0 ? [`${key}:`, ...body] : [`${key}: {}`];
}
