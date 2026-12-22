/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import type { GroupReport, MemberReport } from '@/api/types';

export type Tone = 'accent' | 'ok' | 'warn' | 'danger' | 'muted';

/** A group as BluOS sees it: who can be primary, in order, and who joins as a secondary. */
interface GroupLayout {
  primaries: string[];
  secondaries: string[];
  /** Added by an action. They stay until stop all, break all, or a remove action. */
  added: string[];
}

export function groupLayout(report: GroupReport): GroupLayout {
  // With no leaders configured, the first room that answers leads.
  const primaries = report.leaders.length > 0 ? report.leaders : report.rooms.slice(0, 1);
  return {
    primaries,
    secondaries: report.rooms.filter((room) => !primaries.includes(room)),
    added: report.extra_rooms,
  };
}

export function playerCount(report: GroupReport): number {
  return report.rooms.length + report.extra_rooms.length;
}

/** What a player is doing in this group, in BluOS words. */
export function memberStatus(member: MemberReport | undefined): {
  label: string;
  tone: Tone;
} {
  if (!member) return { label: 'Not read', tone: 'muted' };
  switch (member.role) {
    case 'leads':
      return { label: 'Primary now', tone: 'accent' };
    case 'follows':
      return { label: 'In the group', tone: 'ok' };
    case 'elsewhere':
      return { label: member.detail, tone: 'warn' };
    case 'alone':
      return { label: 'Not grouped', tone: 'muted' };
    case 'down':
      return { label: 'Not answering', tone: 'danger' };
  }
}

/** One sentence on the group as it is now. */
export function groupSentence(report: GroupReport): string {
  const count = playerCount(report);
  const there = count - report.down.length;
  const players = `${count} ${count === 1 ? 'player' : 'players'}`;
  switch (report.state) {
    case 'right':
      if (count > 1 && there === 1) return `${players}. Only ${report.leader} answers.`;
      if (count === 1) return `${players}, ${report.leader}.`;
      return report.down.length > 0
        ? `${players}, ${there} of them grouped with ${report.leader} as primary. The others do not answer.`
        : `${players}, grouped with ${report.leader} as primary.`;
    case 'fallback':
      return `${players}. ${groupLayout(report).primaries[0]} is not available, so ${report.leader} is primary.`;
    case 'wrong':
      if (!report.leader) return `${players}. Not grouped yet. The next scene groups them.`;
      if (report.leader === report.next_leader) {
        return `${players}. ${report.leader} is primary now. The next scene fixes the grouping.`;
      }
      return `${players}. ${report.leader} is primary now. The next scene makes ${report.next_leader} primary.`;
    case 'fixed':
    case 'down':
      return `${players}. ${report.detail}.`;
  }
}
