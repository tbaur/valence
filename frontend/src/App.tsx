/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { Navigate, Route, Routes } from 'react-router';
import { ActionsPage } from '@/components/ActionsPage';
import { ConfigPage } from '@/components/ConfigPage';
import { GroupPage } from '@/components/GroupPage';
import { RunsPage } from '@/components/RunsPage';
import { ScenePage } from '@/components/ScenePage';
import { ScenesPage } from '@/components/ScenesPage';
import { ShortcutsPage } from '@/components/ShortcutsPage';
import { Sidebar } from '@/components/Sidebar';
import { SourcesPage } from '@/components/SourcesPage';
import { useFirstPaint } from '@/hooks/useFirstPaint';
import { useLiveData } from '@/hooks/useLiveData';
import { useResource } from '@/hooks/useResource';
import { useAnnouncer } from '@/store/announcer';

/** ``resumed``: the store already holds what the page showed before a reload. */
export function App({ resumed = false }: { resumed?: boolean }) {
  const isReady = useFirstPaint(resumed);
  const announced = useAnnouncer((state) => state.message);
  useLiveData();
  return (
    <div className="shell" style={isReady ? undefined : { visibility: 'hidden' }}>
      <Sidebar />
      <main className="main">
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/groups/:key" element={<GroupPage />} />
          <Route path="/playlists" element={<ScenesPage kind="playlist" />} />
          <Route path="/albums" element={<ScenesPage kind="album" />} />
          <Route path="/stations" element={<ScenesPage kind="station" />} />
          <Route path="/scenes/:id" element={<ScenePage />} />
          <Route path="/actions" element={<ActionsPage />} />
          <Route path="/sources" element={<SourcesPage />} />
          <Route path="/activity" element={<RunsPage />} />
          <Route path="/config" element={<ConfigPage />} />
          <Route path="/shortcuts" element={<ShortcutsPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
      <p className="sr-only" role="status">
        {announced}
      </p>
    </div>
  );
}

/** The first group is the home page. With no groups, the scenes are. */
function Home() {
  const groups = useResource('groups');
  if (groups.error) return <Navigate to="/playlists" replace />;
  if (!groups.data) return <div className="page empty">Loading…</div>;
  const first = groups.data[0];
  return <Navigate to={first ? `/groups/${first.key}` : '/playlists'} replace />;
}
