/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { configYaml, yamlScalar } from '@/lib/configYaml';
import {
  activityLine,
  activityWhen,
  latencyLabel,
  groupTitle,
  repeatLabel,
  sceneSettings,
  sectionLabel,
  stopFirstLabel,
} from '@/lib/format';
import { groupLayout, groupSentence, memberStatus } from '@/lib/group';
import { ID_ALPHABET, ID_LENGTH, newId } from '@/lib/ids';
import { actionLink, sceneLink, sceneYaml } from '@/lib/links';
import { ACTIONS, GROUP, PLAYLIST, SCENE, SOURCES } from './fixtures';

describe('links', () => {
  it('builds the play and action links from the page origin', () => {
    expect(sceneLink('https://valence.example.com', 'k7m2q9xw')).toBe(
      'https://valence.example.com/v1/play/k7m2q9xw',
    );
    expect(actionLink('https://valence.example.com', 's2t3p4q5')).toBe(
      'https://valence.example.com/v1/actions/s2t3p4q5',
    );
  });

  it('writes a scene block that quotes the name', () => {
    const source = { ...PLAYLIST, name: 'Mix: "Late"' };
    expect(sceneYaml('k7m2q9xw', source, 'house')).toBe(
      [
        '  k7m2q9xw:',
        '    name: "Mix: \\"Late\\""',
        '    group: house',
        '    source: { kind: playlist, id: p.AAAAAAAAAA1 }',
        '',
      ].join('\n'),
    );
  });

  it('writes album defaults into the copied scene', () => {
    const source = SOURCES.sources.find((item) => item.kind === 'album');
    if (!source) throw new Error('missing album fixture');
    expect(sceneYaml('a3b4c5d6', source, 'house')).toBe(
      [
        '  a3b4c5d6:',
        '    name: "Album One"',
        '    group: house',
        '    source: { kind: album, id: l.0000001 }',
        '    shuffle: false',
        '    repeat: off',
        '',
      ].join('\n'),
    );
  });

  it('cuts a long name between characters, not inside one', () => {
    const source = { ...PLAYLIST, name: `${'x'.repeat(79)}🎄🎄` };
    expect(sceneYaml('k7m2q9xw', source, 'house')).toContain(`    name: "${'x'.repeat(79)}🎄"\n`);
  });

  it('cuts a long name to what the config accepts', () => {
    const source = { ...PLAYLIST, name: 'x'.repeat(120) };
    expect(sceneYaml('k7m2q9xw', source, 'house')).toContain(`    name: "${'x'.repeat(80)}"\n`);
  });
});

describe('ids', () => {
  it('uses the backend alphabet and length', () => {
    expect(ID_ALPHABET).toBe('abcdefghijkmnpqrstuvwxyz23456789');
    const ids = new Set(Array.from({ length: 200 }, newId));
    expect(ids.size).toBe(200);
    for (const id of ids) {
      expect(id).toMatch(new RegExp(`^[${ID_ALPHABET}]{${ID_LENGTH}}$`));
    }
  });

  it('starts with a letter, because YAML reads digits alone as a number', () => {
    const fill = vi.spyOn(crypto, 'getRandomValues');
    // 24 is the 2 in the alphabet, 0 is the a.
    for (const first of [24, 0]) {
      fill.mockImplementationOnce((bytes) => {
        if (bytes instanceof Uint8Array) bytes.fill(24).fill(first, 0, 1);
        return bytes;
      });
    }
    expect(newId()).toBe('a2222222');
    fill.mockRestore();
  });
});

describe('format', () => {
  const now = Date.parse('2026-01-01T12:00:00Z');

  it('gives the clock time, and the date on another day', () => {
    const zone = 'UTC';
    expect(activityWhen('', now, zone)).toBe('unknown');
    expect(activityWhen('nonsense', now, zone)).toBe('unknown');
    expect(activityWhen('2026-01-01T11:59:30Z', now, zone)).toBe('11:59 am');
    expect(activityWhen('2026-01-01T16:32:00Z', now, zone)).toBe('4:32 pm');
    const later = Date.parse('2026-06-01T23:32:00Z');
    expect(activityWhen('2026-06-01T20:08:00Z', later, zone)).toBe('8:08 pm');
    const nextDay = Date.parse('2026-06-02T16:32:00Z');
    expect(activityWhen('2026-06-01T16:32:00Z', nextDay, zone)).toBe('Jun 1, 4:32 pm');
    expect(activityWhen('2025-11-08T16:32:00Z', nextDay, zone)).toBe('Nov 8, 2025, 4:32 pm');
    expect(activityLine('2026-06-01T20:08:00Z', 3200, later, zone)).toBe(
      '8:08 pm (Latency: 3.2 sec)',
    );
  });

  it('dates another calendar day even when it is inside 24 hours', () => {
    const zone = 'UTC';
    const afternoon = Date.parse('2026-06-02T16:32:00Z');
    expect(activityWhen('2026-06-02T00:02:00Z', afternoon, zone)).toBe('12:02 am');
    expect(activityWhen('2026-06-01T23:30:00Z', afternoon, zone)).toBe('Jun 1, 11:30 pm');
    expect(activityWhen('2026-06-03T01:00:00Z', afternoon, zone)).toBe('Jun 3, 1:00 am');
    expect(activityWhen('2025-12-31T23:30:00Z', Date.parse('2026-01-01T10:00:00Z'), zone)).toBe(
      'Dec 31, 2025, 11:30 pm',
    );
  });

  it('keeps the calendar day when the clock shifts', () => {
    const zone = 'America/New_York';
    // March 7, 11:30 pm Eastern, the evening before the spring-forward.
    expect(activityWhen('2026-03-08T04:30:00Z', Date.parse('2026-03-08T19:00:00Z'), zone)).toBe(
      'Mar 7, 11:30 pm',
    );
    // November 1, 12:30 am Eastern, still that fall-back day more than 24 hours later.
    expect(activityWhen('2026-11-01T04:30:00Z', Date.parse('2026-11-02T04:59:00Z'), zone)).toBe(
      '12:30 am',
    );
  });

  it('labels durations, group keys, and scene settings', () => {
    expect(latencyLabel(3200)).toBe('3.2 sec');
    expect(latencyLabel(5400)).toBe('5.4 sec');
    expect(groupTitle('group-two')).toBe('Group two');
    expect(['made-for-you', 'library', 'brand-new'].map(sectionLabel)).toEqual([
      'Made for You',
      'your library',
      'brand new',
    ]);
    expect(repeatLabel('track')).toBe('One track');
    expect(stopFirstLabel('outside-bluos')).toBe('Players on AirPlay, Roon, or an input');
  });

  it('summarises scene settings', () => {
    expect(sceneSettings(SCENE)).toBe('Shuffle · Repeat queue');
    expect(
      sceneSettings({
        ...SCENE,
        shuffle: false,
        repeat: 'off',
        stop_first: 'always',
      }),
    ).toBe('In order · No repeat · Stops players first');
    expect(
      sceneSettings({
        ...SCENE,
        source: { kind: 'station', id: 'ra.1' },
        stop_first: 'outside-bluos',
      }),
    ).toBe('Station · Stops AirPlay and inputs first');
    expect(
      sceneSettings({
        ...SCENE,
        source: { kind: 'album', id: 'l.0000001' },
        shuffle: false,
        repeat: 'off',
      }),
    ).toBe('In order · No repeat');
  });
});

describe('group', () => {
  it('splits the players into primaries, secondaries, and added players', () => {
    expect(groupLayout(GROUP)).toEqual({
      primaries: ['Zone One'],
      secondaries: ['Zone Two', 'Zone Three'],
      added: ['Zone Five'],
    });
  });

  it('makes the first room the primary when no leaders are configured', () => {
    expect(groupLayout({ ...GROUP, leaders: [] }).primaries).toEqual(['Zone One']);
  });

  it('says what each player is doing in BluOS words', () => {
    expect(GROUP.members.map((member) => memberStatus(member).label)).toEqual([
      'Not answering',
      'Primary now',
      'Follows Zone Six',
      'In the group',
    ]);
    expect(memberStatus(undefined)).toEqual({
      label: 'Not read',
      tone: 'muted',
    });
  });

  it('describes the group in one sentence', () => {
    expect(groupSentence(GROUP)).toBe(
      '4 players. Zone One is not available, so Zone Two is primary.',
    );
    for (const state of ['fixed', 'down'] as const) {
      expect(groupSentence({ ...GROUP, state, detail: 'Why' })).toBe('4 players. Why.');
    }
    const right = { ...GROUP, state: 'right' as const };
    expect(groupSentence({ ...right, down: [] })).toBe(
      '4 players, grouped with Zone Two as primary.',
    );
    expect(groupSentence(right)).toBe(
      '4 players, 3 of them grouped with Zone Two as primary. The others do not answer.',
    );
    const down = ['Zone One', 'Zone Three', 'Zone Five'];
    expect(groupSentence({ ...right, down })).toBe('4 players. Only Zone Two answers.');
    const one = { ...right, rooms: ['Zone Two'], extra_rooms: [], down: [] };
    expect(groupSentence(one)).toBe('1 player, Zone Two.');
    const wrong = { ...GROUP, state: 'wrong' as const };
    expect(groupSentence({ ...wrong, leader: '', next_leader: 'Zone One' })).toBe(
      '4 players. Not grouped yet. The next scene groups them.',
    );
    expect(groupSentence({ ...wrong, next_leader: 'Zone One' })).toBe(
      '4 players. Zone Two is primary now. The next scene makes Zone One primary.',
    );
    expect(groupSentence(wrong)).toBe(
      '4 players. Zone Two is primary now. The next scene fixes the grouping.',
    );
  });
});

describe('config yaml', () => {
  it('quotes only the scalars that YAML could misread', () => {
    expect(yamlScalar('Zone One')).toBe('Zone One');
    expect(yamlScalar('p.AAAAAAAAAA1')).toBe('p.AAAAAAAAAA1');
    expect(yamlScalar('Mix: Late')).toBe('"Mix: Late"');
    expect(yamlScalar('yes')).toBe('"yes"');
    expect(yamlScalar(' padded')).toBe('" padded"');
    expect(yamlScalar('2024')).toBe('"2024"');
    expect(yamlScalar('1e3')).toBe('"1e3"');
    // YAML reads these as numbers too, in base 2 and 16.
    for (const number of ['0b0', '0b1_0', '0x4_e', '0x_8', '0o7']) {
      expect(yamlScalar(number)).toBe(`"${number}"`);
    }
  });

  it('keeps album shuffle and repeat when they are not the album defaults', () => {
    const scene = {
      ...SCENE,
      source: { kind: 'album' as const, id: 'l.0000001' },
      shuffle: true,
      repeat: 'queue' as const,
    };
    const yaml = configYaml({ groups: [GROUP], scenes: [scene], actions: [] });
    expect(yaml).toContain('    shuffle: true\n');
    expect(yaml).toContain('    repeat: queue\n');
    const defaults = configYaml({
      groups: [GROUP],
      scenes: [{ ...scene, shuffle: false, repeat: 'off' }],
      actions: [],
    });
    expect(defaults).not.toContain('shuffle:');
    expect(defaults).not.toContain('repeat:');
  });

  it('writes the config as Valence loaded it', () => {
    const scene = { ...SCENE, shuffle: false, stop_first: 'always' as const };
    expect(configYaml({ groups: [GROUP], scenes: [scene], actions: ACTIONS })).toBe(
      [
        'groups:',
        '  house:',
        '    leaders: [Zone One]',
        '    rooms:',
        '      - Zone One',
        '      - Zone Two',
        '      - Zone Three',
        'scenes:',
        '  k7m2q9xw:',
        '    name: Winter Mix',
        '    group: house',
        '    source: { kind: playlist, id: p.AAAAAAAAAA1 }',
        '    shuffle: false',
        '    stop_first: always',
        'actions:',
        '  s2t3p4q5: { name: Stop all, do: stop-all }',
        '  a2d3z4f5: { name: Add Zone Five, do: add-rooms, group: house, rooms: [Zone Five] }',
        '',
      ].join('\n'),
    );
  });

  it('quotes keys that YAML would not read as text', () => {
    const yaml = configYaml({
      groups: [{ ...GROUP, key: 'on' }],
      scenes: [{ ...SCENE, id: '23456789', group: 'on' }],
      actions: [{ id: '2e345678', name: 'Add', do: 'add-rooms', group: 'on', rooms: ['Zone One'] }],
    });
    expect(yaml).toContain('  "on":\n');
    expect(yaml).toContain('  "23456789":\n');
    expect(yaml).toContain('    group: "on"\n');
    expect(yaml).toContain(
      '  "2e345678": { name: Add, do: add-rooms, group: "on", rooms: [Zone One] }',
    );
  });

  it('writes an empty section as an empty map', () => {
    expect(configYaml({ groups: [], scenes: [], actions: [] })).toBe(
      'groups: {}\nscenes: {}\nactions: {}\n',
    );
  });
});
