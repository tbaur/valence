/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { useLayoutEffect, useRef, type ReactNode } from 'react';
import { Link, NavLink, useLocation, useMatch } from 'react-router';
import type { GroupReport, SourceKind } from '@/api/types';
import { Art, Equalizer } from '@/components/Layout';
import { useResource } from '@/hooks/useResource';
import { groupTitle, UNKNOWN_TITLE } from '@/lib/format';
import { playerCount } from '@/lib/group';

export function Sidebar() {
  const groups = useResource('groups');
  const scenes = useResource('scenes');
  const actions = useResource('actions');
  const reports = groups.data ?? [];
  const sceneList = scenes.data ?? [];
  const count = (kind: SourceKind) =>
    scenes.data ? sceneList.filter((scene) => scene.source.kind === kind).length : undefined;
  const sceneId = useMatch('/scenes/:id')?.params.id;
  const openKind = sceneList.find((scene) => scene.id === sceneId)?.source.kind;
  const nav = useRef<HTMLElement>(null);
  const { pathname } = useLocation();

  // On a phone the menu is one line that scrolls sideways. Bring the open page into view.
  useLayoutEffect(() => {
    if (nav.current) centerCurrent(nav.current);
  }, [pathname, openKind, reports.length]);

  return (
    <aside className="sidebar">
      <Link to="/" className="sidebar-brand">
        <span className="brand">
          Valence <span className="brand-tagline">works with BluOS</span>
        </span>
      </Link>
      {reports.map((report) => (
        <GroupNowPlaying key={report.key} report={report} />
      ))}
      <nav ref={nav} className="sidebar-nav" aria-label="Pages">
        <NavSection title="Groups">
          {reports.map((report) => (
            <NavItem
              key={report.key}
              to={`/groups/${report.key}`}
              label={groupTitle(report.key)}
              count={playerCount(report)}
            />
          ))}
          {groups.data && reports.length === 0 ? <p className="nav-empty">No groups</p> : null}
        </NavSection>
        <NavSection title="Scenes">
          <NavItem
            to="/playlists"
            label="Playlists"
            count={count('playlist')}
            isWithin={openKind === 'playlist'}
          />
          <NavItem
            to="/albums"
            label="Albums"
            count={count('album')}
            isWithin={openKind === 'album'}
          />
          <NavItem
            to="/stations"
            label="Stations"
            count={count('station')}
            isWithin={openKind === 'station'}
          />
        </NavSection>
        <NavSection title="Actions">
          <NavItem to="/actions" label="Grouping" count={actions.data?.length} />
        </NavSection>
        <NavSection title="Library">
          <NavItem to="/sources" label="Sources" />
          <NavItem to="/config" label="Config" />
          <NavItem to="/shortcuts" label="Shortcuts" />
          <NavItem to="/activity" label="Activity" />
        </NavSection>
      </nav>
      <Version />
    </aside>
  );
}

function centerCurrent(nav: HTMLElement): void {
  const item = nav.querySelector('[aria-current="page"], .is-within');
  if (!item) return;
  const { left, width } = item.getBoundingClientRect();
  const box = nav.getBoundingClientRect();
  nav.scrollLeft += left - box.left - (box.width - width) / 2;
}

function GroupNowPlaying({ report }: { report: GroupReport }) {
  const playing = report.now_playing;
  if (!playing || !report.playing) return null;
  return (
    <Link
      to={`/groups/${report.key}`}
      className="sidebar-playing"
      aria-label={`Now playing in ${groupTitle(report.key)}: ${playing.title || UNKNOWN_TITLE}`}
    >
      <Art src={playing.image} kind="track" size="sm" />
      <span className="sidebar-playing-text">
        <span className="sidebar-playing-title">{playing.title || UNKNOWN_TITLE}</span>
        <span className="sidebar-playing-sub">
          <Equalizer /> {groupTitle(report.key)}
          {playing.subtitle ? ` · ${playing.subtitle}` : ''}
        </span>
      </span>
    </Link>
  );
}

function NavSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="nav-section">
      <h2 className="nav-title">{title}</h2>
      <ul className="nav-list">{children}</ul>
    </div>
  );
}

interface NavItemProps {
  to: string;
  label: string;
  count?: number;
  /** The open page sits under this item, such as a scene under Playlists. */
  isWithin?: boolean;
}

function NavItem({ to, label, count, isWithin = false }: NavItemProps) {
  return (
    <li>
      <NavLink to={to} className={isWithin ? 'nav-item is-within' : 'nav-item'}>
        <span>{label}</span>
        {count !== undefined ? <span className="nav-count">{count}</span> : null}
      </NavLink>
    </li>
  );
}

function Version() {
  const version = useResource('health').data?.version;

  return (
    <p className="sidebar-foot">
      {version ? (
        <>
          <a href="https://github.com/tbaur/valence">Valence v{version}</a>
          {' / by tbaur'}
        </>
      ) : null}
    </p>
  );
}
