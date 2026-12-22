/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { Link, Navigate, useParams } from 'react-router';
import { api } from '@/api/client';
import type { Action, GroupReport, MemberReport, NowPlaying, Room, Scene } from '@/api/types';
import { Art, Equalizer, PageHead, Section, StatusDot } from '@/components/Layout';
import { PageState } from '@/components/PageState';
import { useResource } from '@/hooks/useResource';
import { useDataStore } from '@/store/dataStore';
import { emptyText } from '@/lib/emptyText';
import { groupTitle, sceneSettings, UNKNOWN_TITLE } from '@/lib/format';
import { groupLayout, groupSentence, memberStatus } from '@/lib/group';

export function GroupPage() {
  const { key = '' } = useParams();
  const groups = useResource('groups');
  const report = groups.data?.find((group) => group.key === key);

  if (groups.data && !report) return <Navigate to="/" replace />;

  return (
    <div className="page">
      <PageHead
        crumbs={[{ label: 'Groups' }]}
        title={groupTitle(key)}
        sub={report ? groupSentence(report) : undefined}
      />
      <PageState error={groups.error} hasData={report !== undefined}>
        {report ? <GroupBody report={report} /> : null}
      </PageState>
    </div>
  );
}

function GroupBody({ report }: { report: GroupReport }) {
  const scenes = useResource('scenes');
  const actions = useResource('actions');
  const groupScenes = (scenes.data ?? [])
    .filter((scene) => scene.group === report.key)
    .sort((a, b) => a.name.localeCompare(b.name));
  const groupActions = (actions.data ?? []).filter((action) => action.group === report.key);

  return (
    <div className="columns">
      <div className="column">
        {report.now_playing && report.playing ? (
          <Section title="Now playing">
            <NowPlayingCard playing={report.now_playing} primary={report.leader} />
          </Section>
        ) : null}
        <Players report={report} />
        <OtherPlayers report={report} actions={actions.data ?? []} />
      </div>
      <div className="column">
        <GroupScenes
          scenes={groupScenes}
          none={emptyText(scenes, 'No scenes play in this group yet.')}
        />
        {groupActions.length > 0 ? <GroupActions actions={groupActions} /> : null}
      </div>
    </div>
  );
}

function NowPlayingCard({ playing, primary }: { playing: NowPlaying; primary: string }) {
  return (
    <div className="now-playing">
      <Art src={playing.image} kind="track" size="lg" />
      <div className="now-playing-text">
        <span className="eyebrow">
          <Equalizer /> Playing
        </span>
        <span className="now-playing-title">{playing.title || UNKNOWN_TITLE}</span>
        {playing.subtitle ? <span className="muted">{playing.subtitle}</span> : null}
        <span className="faint">
          {playing.service ? `${playing.service} · ` : ''}on {primary}
        </span>
      </div>
    </div>
  );
}

function Players({ report }: { report: GroupReport }) {
  const rooms = useResource('rooms');
  const layout = groupLayout(report);
  const members = new Map(report.members.map((member) => [member.name, member]));
  const found = new Map((rooms.data?.rooms ?? []).map((room) => [room.name, room]));
  const secondaries = [...layout.secondaries, ...layout.added];
  const hasLeaders = report.leaders.length > 0;

  return (
    <>
      <Section
        title="Primary"
        hint={
          hasLeaders ? (
            'The first player in this list that answers becomes the primary. The rest join as secondaries.'
          ) : (
            <>
              The first player that answers becomes the primary, because the config has no{' '}
              <code>leaders</code> for this group.
            </>
          )
        }
      >
        <ol className="list" aria-label="Primary, in order">
          {layout.primaries.map((name, index) => (
            <PlayerRow
              key={name}
              name={name}
              rank={index + 1}
              member={members.get(name)}
              room={found.get(name)}
              isScanned={rooms.data !== undefined}
            />
          ))}
        </ol>
      </Section>
      <Section title="Secondaries" hint="They join the primary when a scene plays.">
        {secondaries.length === 0 ? (
          <p className="empty">Only the primary plays in this group.</p>
        ) : (
          <ul className="list list-tree" aria-label="Secondaries">
            {secondaries.map((name) => (
              <PlayerRow
                key={name}
                name={name}
                member={members.get(name)}
                room={found.get(name)}
                isScanned={rooms.data !== undefined}
                isAdded={layout.added.includes(name)}
              />
            ))}
          </ul>
        )}
      </Section>
    </>
  );
}

interface PlayerRowProps {
  name: string;
  member?: MemberReport;
  room?: Room;
  isScanned: boolean;
  rank?: number;
  isAdded?: boolean;
}

function PlayerRow({ name, member, room, isScanned, rank, isAdded }: PlayerRowProps) {
  const isPrimaryNow = member?.role === 'leads';
  // A backup primary that is in the group today is one of its secondaries.
  const status =
    rank !== undefined && member?.role === 'follows'
      ? { label: 'Secondary now', tone: 'ok' as const }
      : memberStatus(member);
  const notes = [
    isAdded ? 'Added by an action' : '',
    isScanned && !room ? 'Not found on the network' : '',
    room?.missing ? 'Missing from the last scan' : '',
  ].filter(Boolean);
  return (
    <li className="row">
      {rank !== undefined ? (
        <span className="rank" data-current={isPrimaryNow}>
          {rank}
        </span>
      ) : null}
      <span className="row-main">
        <span className="row-title">{name}</span>
        {notes.length > 0 ? <span className="row-sub warn">{notes.join(' · ')}</span> : null}
      </span>
      <StatusDot tone={status.tone} label={status.label} />
    </li>
  );
}

function OtherPlayers({ report, actions }: { report: GroupReport; actions: Action[] }) {
  const rooms = useResource('rooms');
  const scenes = useResource('scenes');
  const findPlayers = async () => {
    await rooms.refresh(api.scanRooms);
    // A room that was found again is in the group and in the scenes too.
    useDataStore.getState().reloadLive();
    await scenes.reload();
  };
  const inGroup = new Set([...report.rooms, ...report.extra_rooms]);
  const others = (rooms.data?.rooms ?? [])
    .filter((room) => !inGroup.has(room.name))
    .sort((a, b) => a.name.localeCompare(b.name));
  const addedBy = new Map(
    actions
      .filter((action) => action.do === 'add-rooms' && action.group === report.key)
      .flatMap((action) => (action.rooms ?? []).map((room) => [room, action.name] as const)),
  );

  return (
    <Section
      title="Other players"
      hint="Players on the network that are not in this group."
      actions={
        <button
          type="button"
          className="btn btn-compact"
          disabled={rooms.isRefreshing}
          onClick={() => void findPlayers()}
        >
          {rooms.isRefreshing ? 'Finding…' : 'Find players'}
        </button>
      }
    >
      {others.length === 0 ? (
        <p className="empty">{emptyText(rooms, 'Every player found is in this group.')}</p>
      ) : (
        <ul className="list" aria-label="Other players">
          {others.map((room) => (
            <li key={room.name} className="row">
              <span className="row-main">
                <span className="row-title">{room.name}</span>
                {addedBy.has(room.name) ? (
                  <span className="row-sub">Joins with “{addedBy.get(room.name)}”</span>
                ) : null}
              </span>
              {room.missing ? <StatusDot tone="warn" label="Missing from the last scan" /> : null}
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

function GroupScenes({ scenes, none }: { scenes: Scene[]; none: string }) {
  return (
    <Section title="Scenes" hint="A scene groups these players and starts its music.">
      {scenes.length === 0 ? (
        <p className="empty">{none}</p>
      ) : (
        <ul className="list scene-list" aria-label="Scenes in this group">
          {scenes.map((scene) => (
            <li key={scene.id}>
              <Link to={`/scenes/${scene.id}`} className="row row-link">
                <Art src={scene.source_image} kind={scene.source.kind} size="sm" />
                <span className="row-main">
                  <span className="row-title">{scene.name}</span>
                  <span className="row-sub">{sceneSettings(scene)}</span>
                </span>
                {scene.healthy ? null : <StatusDot tone="warn" label="Needs attention" />}
                <span className="chevron" aria-hidden="true">
                  ›
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

function GroupActions({ actions }: { actions: Action[] }) {
  return (
    <Section title="Actions on this group">
      <ul className="list">
        {actions.map((action) => (
          <li key={action.id}>
            <Link to="/actions" className="row row-link">
              <span className="row-main">
                <span className="row-title">{action.name}</span>
                <span className="row-sub">
                  {action.do === 'add-rooms' ? 'Adds' : 'Takes out'}{' '}
                  {(action.rooms ?? []).join(', ')}
                </span>
              </span>
              <span className="chevron" aria-hidden="true">
                ›
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </Section>
  );
}
