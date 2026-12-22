/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { useState } from 'react';
import { Link } from 'react-router';
import type { Scene, SourceKind } from '@/api/types';
import { CopyButton } from '@/components/CopyButton';
import { Art, PageHead, StatusDot } from '@/components/Layout';
import { LinkNote } from '@/components/LinkNote';
import { PageState } from '@/components/PageState';
import { useResource } from '@/hooks/useResource';
import { groupTitle, sceneSettings } from '@/lib/format';
import { sceneLink } from '@/lib/links';

const TITLES: Record<SourceKind, { title: string; none: string }> = {
  playlist: {
    title: 'Playlists',
    none: 'No playlist scenes yet. Copy one from Sources.',
  },
  album: {
    title: 'Albums',
    none: 'No album scenes yet. Copy one from Sources.',
  },
  station: {
    title: 'Stations',
    none: 'No station scenes yet. Copy one from Sources.',
  },
};

export function ScenesPage({ kind }: { kind: SourceKind }) {
  const { data, error } = useResource('scenes');
  const [search, setSearch] = useState('');
  const needle = search.trim().toLowerCase();
  const all = (data ?? [])
    .filter((scene) => scene.source.kind === kind)
    .sort((a, b) => a.name.localeCompare(b.name));
  const shown = all.filter((scene) => !needle || scene.name.toLowerCase().includes(needle));
  const { title, none } = TITLES[kind];

  return (
    <div className="page">
      <PageHead
        crumbs={[{ label: 'Scenes' }]}
        title={title}
        sub={
          <>
            A scene groups the players and plays its music. You start it with a Shortcut.{' '}
            <Link to="/shortcuts" className="inline-link">
              How to make the Shortcut
            </Link>
          </>
        }
      />
      <LinkNote />
      <PageState
        error={error}
        hasData={data !== undefined}
        isEmpty={all.length === 0}
        emptyText={none}
      >
        <div className="toolbar">
          <input
            type="search"
            className="search"
            placeholder={`Search ${title.toLowerCase()}`}
            aria-label="Search scenes"
            value={search}
            maxLength={100}
            onChange={(event) => {
              setSearch(event.target.value);
            }}
          />
          <span className="faint">{needle ? `${shown.length} of ${all.length}` : all.length}</span>
        </div>
        {shown.length === 0 ? (
          <p className="empty">No scenes match.</p>
        ) : (
          <ul className="list" aria-label={title}>
            {shown.map((scene) => (
              <SceneRow key={scene.id} scene={scene} />
            ))}
          </ul>
        )}
      </PageState>
    </div>
  );
}

function SceneRow({ scene }: { scene: Scene }) {
  return (
    <li className="row">
      <Link to={`/scenes/${scene.id}`} className="row-link-area">
        <Art src={scene.source_image} kind={scene.source.kind} size="sm" />
        <span className="row-main">
          <span className="row-title">{scene.name}</span>
          <span className="row-sub">
            {scene.source_name || scene.source.id} · {groupTitle(scene.group)} ·{' '}
            {sceneSettings(scene)}
          </span>
          {scene.problems.length > 0 ? (
            <span className="row-sub warn">{scene.problems.join(' ')}</span>
          ) : null}
        </span>
      </Link>
      {scene.healthy ? null : <StatusDot tone="warn" label="Needs attention" />}
      <CopyButton
        label="Copy link"
        ariaLabel={`Copy link for ${scene.name}`}
        iconOnly
        text={sceneLink(window.location.origin, scene.id)}
      />
      <span className="chevron" aria-hidden="true">
        ›
      </span>
    </li>
  );
}
