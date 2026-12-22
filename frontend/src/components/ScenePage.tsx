/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { useState, type ReactNode } from 'react';
import { Link, Navigate, useParams } from 'react-router';
import { api, ApiError } from '@/api/client';
import type { Scene, SceneCheck, SourceKind } from '@/api/types';
import { CopyButton } from '@/components/CopyButton';
import { Art, PageHead, Section, StatusDot } from '@/components/Layout';
import { LinkNote } from '@/components/LinkNote';
import { PageState } from '@/components/PageState';
import { PlayButton } from '@/components/PlayButton';
import { RunList } from '@/components/RunsPage';
import { useResource } from '@/hooks/useResource';
import { emptyText } from '@/lib/emptyText';
import { groupTitle, repeatLabel, stopFirstLabel } from '@/lib/format';
import { SHARED_SHORTCUT, sceneLink } from '@/lib/links';

const RECENT_RUNS = 8;

const LISTS: Record<SourceKind, { label: string; path: string }> = {
  playlist: { label: 'Playlists', path: '/playlists' },
  album: { label: 'Albums', path: '/albums' },
  station: { label: 'Stations', path: '/stations' },
};

const KIND_LABEL: Record<SourceKind, string> = {
  playlist: 'Playlist',
  album: 'Album',
  station: 'Station',
};

function sourceCaption(scene: Scene): string {
  if (scene.source_name) return scene.source_name;
  // An album that has left Recently Added keeps its id. It is not missing.
  if (scene.source.kind === 'album') return scene.source.id;
  if (!scene.catalog_loaded) return scene.source.id;
  return scene.source.kind === 'station' ? 'Not in Apple Music radio' : 'Not in the library';
}

export function ScenePage() {
  const { id = '' } = useParams();
  const scenes = useResource('scenes');
  const scene = scenes.data?.find((item) => item.id === id);

  if (scenes.data && !scene) return <Navigate to="/playlists" replace />;

  return (
    <div className="page">
      <PageState error={scenes.error} hasData={scene !== undefined}>
        {scene ? <SceneDetail scene={scene} /> : null}
      </PageState>
    </div>
  );
}

function SceneDetail({ scene }: { scene: Scene }) {
  const runs = useResource('runs');
  const [failure, setFailure] = useState('');
  const isStation = scene.source.kind === 'station';
  const list = LISTS[scene.source.kind];
  const link = sceneLink(window.location.origin, scene.id);
  const recent = (runs.data ?? []).filter((run) => run.target_id === scene.id);

  return (
    <>
      <PageHead
        media={<Art src={scene.source_image} kind={scene.source.kind} size="xl" />}
        crumbs={[{ label: 'Scenes' }, { label: list.label, to: list.path }]}
        title={scene.name}
        sub={
          <>
            {sourceCaption(scene)} · plays in{' '}
            <Link to={`/groups/${scene.group}`} className="inline-link">
              {groupTitle(scene.group)}
            </Link>
          </>
        }
        actions={
          <>
            <PlayButton
              play={() => api.playScene(scene.id)}
              ariaLabel={`Play ${scene.name}`}
              onFailure={setFailure}
              showLabel
              className="btn btn-play"
            />
            <CopyButton label="Copy Shortcut link" className="btn" text={link} />
          </>
        }
      />
      <LinkNote />
      {failure ? (
        <div className="error-banner" role="alert">
          {failure}
        </div>
      ) : null}
      <div className="columns">
        <div className="column">
          <Section title="Settings">
            <dl className="list settings">
              <Setting label="Group">
                <Link to={`/groups/${scene.group}`}>{groupTitle(scene.group)}</Link>
              </Setting>
              <Setting label="Source">
                {KIND_LABEL[scene.source.kind]} <code className="faint">{scene.source.id}</code>
              </Setting>
              {isStation ? null : (
                <>
                  <Setting label="Shuffle">{scene.shuffle ? 'On' : 'Off'}</Setting>
                  <Setting label="Repeat">{repeatLabel(scene.repeat)}</Setting>
                </>
              )}
              <Setting label="Stop first">{stopFirstLabel(scene.stop_first)}</Setting>
              <Setting label="Scene id">
                <code>{scene.id}</code>
              </Setting>
            </dl>
          </Section>
          <Section
            title="Shortcut"
            hint={
              <>
                In{' '}
                <Link to={`/shortcuts?for=${scene.id}`} className="inline-link">
                  Shortcuts
                </Link>
                : <strong>Get Contents of URL</strong>, Method <strong>POST</strong>, then run{' '}
                {SHARED_SHORTCUT}.
              </>
            }
          >
            <div className="link-box">
              <code>{link}</code>
              <CopyButton label="Copy" className="btn btn-compact" text={link} />
            </div>
          </Section>
        </div>
        <div className="column">
          <SceneHealth scene={scene} />
          <Section title="Recent activity">
            {recent.length === 0 ? (
              <p className="empty">{emptyText(runs, 'This scene has not run yet.')}</p>
            ) : (
              <RunList runs={recent.slice(0, RECENT_RUNS)} />
            )}
          </Section>
        </div>
      </div>
    </>
  );
}

function Setting({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="row">
      <dt className="row-main row-title">{label}</dt>
      <dd className="row-end">{children}</dd>
    </div>
  );
}

function SceneHealth({ scene }: { scene: Scene }) {
  const [check, setCheck] = useState<SceneCheck | null>(null);
  const [checkError, setCheckError] = useState('');
  const [isChecking, setIsChecking] = useState(false);

  const runCheck = async () => {
    setIsChecking(true);
    setCheckError('');
    try {
      setCheck(await api.checkScene(scene.id));
    } catch (error) {
      setCheck(null);
      setCheckError(error instanceof ApiError ? error.message : 'The check failed.');
    } finally {
      setIsChecking(false);
    }
  };

  const problems = check ? check.problems : scene.problems;
  const isHealthy = check ? check.ok : scene.healthy;
  const summary = check
    ? check.ok
      ? `Checked live. ${check.group.next_leader} would be the primary.`
      : 'Checked live.'
    : scene.catalog_loaded
      ? 'From the last read of the players and the library.'
      : 'Apple Music has not been checked yet.';

  return (
    <Section
      title="Ready to play"
      hint="Check asks the players and Apple Music right now. It plays nothing."
      actions={
        <button
          type="button"
          className="btn btn-compact"
          disabled={isChecking}
          onClick={() => void runCheck()}
        >
          {isChecking ? 'Checking…' : 'Check'}
        </button>
      }
    >
      <div className="list">
        <div className="row">
          <span className="row-main">
            <span className="row-title">{isHealthy ? 'Ready' : 'Needs attention'}</span>
            <span className="row-sub">{summary}</span>
          </span>
          <StatusDot tone={isHealthy ? 'ok' : 'warn'} label={isHealthy ? 'Ready' : 'Problem'} />
        </div>
        {problems.map((problem) => (
          <div key={problem} className="row">
            <span className="row-main row-sub warn">{problem}</span>
          </div>
        ))}
        {check?.notes.map((note) => (
          <div key={note} className="row">
            <span className="row-main row-sub">{note}</span>
          </div>
        ))}
        {checkError ? (
          <div className="row">
            <span className="row-main row-sub warn">{checkError}</span>
          </div>
        ) : null}
      </div>
    </Section>
  );
}
