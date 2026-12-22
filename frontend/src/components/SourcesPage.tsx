import { useState } from 'react';
import { api } from '@/api/client';
import type { Scene, Source, SourceKind } from '@/api/types';
import { CopyButton } from '@/components/CopyButton';
import { Art, PageHead } from '@/components/Layout';
import { PageState } from '@/components/PageState';
import { PlayButton } from '@/components/PlayButton';
import { useResource } from '@/hooks/useResource';
import { groupTitle, sectionLabel } from '@/lib/format';
import { newId } from '@/lib/ids';
import { sceneYaml } from '@/lib/links';

const COLUMNS: { kind: SourceKind; title: string; none: string }[] = [
  { kind: 'playlist', title: 'Playlists', none: 'No playlists match.' },
  { kind: 'album', title: 'Albums', none: 'No albums match.' },
  { kind: 'station', title: 'Stations', none: 'No stations match.' },
];

export function SourcesPage() {
  const sources = useResource('sources');
  const groups = useResource('groups');
  const scenes = useResource('scenes');
  const [search, setSearch] = useState('');
  const [group, setGroup] = useState('');
  const [wide, setWide] = useState<SourceKind>('station');

  const groupKeys = (groups.data ?? []).map((report) => report.key);
  const chosenGroup = group || groupKeys[0] || '';
  const needle = search.trim().toLowerCase();
  const all = sources.data?.sources ?? [];
  const shown = all.filter((source) => !needle || source.name.toLowerCase().includes(needle));
  const sceneNames = scenesBySource(scenes.data ?? []);
  const failed = (sources.data?.failed_sections ?? []).map(sectionLabel);
  const cut = (sources.data?.cut_sections ?? []).map(sectionLabel);

  return (
    <div className="page">
      <PageHead
        crumbs={[{ label: 'Library' }]}
        title="Sources"
        sub={
          <>
            The playlists, albums, and stations that your players can see. Press Play to try one. To
            make it a scene, press Copy scene, paste it under <code>scenes:</code> in the config,
            and restart Valence.
          </>
        }
      />
      <div className="toolbar">
        <input
          type="search"
          className="search search-wide"
          placeholder="Search playlists, albums, and stations"
          aria-label="Search by name"
          value={search}
          maxLength={100}
          onChange={(event) => {
            setSearch(event.target.value);
          }}
        />
        {groupKeys.length > 1 ? (
          <select
            className="search"
            aria-label="Group to play in and copy to"
            value={chosenGroup}
            onChange={(event) => {
              setGroup(event.target.value);
            }}
          >
            {groupKeys.map((key) => (
              <option key={key} value={key}>
                {groupTitle(key)}
              </option>
            ))}
          </select>
        ) : null}
        <button
          type="button"
          className="btn btn-compact"
          // A second read would wait behind the first one.
          disabled={sources.isRefreshing || (sources.isLoading && !sources.data)}
          onClick={() => void sources.refresh(api.refreshSources)}
        >
          {sources.isRefreshing ? 'Reading…' : 'Read again'}
        </button>
      </div>
      {failed.length > 0 ? (
        <div className="error-banner" role="status">
          Could not read {failed.join(', ')} from the players. Showing the last read.
        </div>
      ) : null}
      {cut.length > 0 ? (
        <div className="error-banner" role="status">
          Not everything in {cut.join(', ')} is shown, because the list is longer than Valence
          reads.
        </div>
      ) : null}
      <PageState
        error={sources.error}
        hasData={sources.data !== undefined}
        isEmpty={all.length === 0}
        emptyText={
          sources.data?.has_players
            ? 'The players listed no playlists, albums, or stations. Check that one of them is signed in to Apple Music.'
            : 'Valence has found no players. Check that they are on the same network as Valence, then press Read again.'
        }
      >
        <div className="source-columns" data-wide={wide}>
          {COLUMNS.map((column) => {
            const items = shown.filter((source) => source.kind === column.kind);
            const total = all.filter((source) => source.kind === column.kind).length;
            const isWide = column.kind === wide;
            return (
              <section
                key={column.kind}
                className={isWide ? 'source-column is-wide' : 'source-column'}
                aria-labelledby={`sources-${column.kind}`}
                onClick={(event) => {
                  if (!(event.target instanceof Element) || !event.target.closest('button')) {
                    setWide(column.kind);
                  }
                }}
              >
                <h2 className="source-column-head">
                  <button
                    type="button"
                    id={`sources-${column.kind}`}
                    className="source-column-toggle"
                    aria-pressed={isWide}
                    title={isWide ? undefined : `Make ${column.title} wider`}
                    onClick={() => {
                      setWide(column.kind);
                    }}
                  >
                    {column.title}
                    <span className="source-count">
                      {needle ? `${items.length} of ${total}` : total}
                    </span>
                  </button>
                </h2>
                {items.length === 0 ? (
                  <p className="empty">{column.none}</p>
                ) : (
                  <ul className="source-list">
                    {items.map((source) => (
                      <SourceRow
                        key={source.id}
                        source={source}
                        group={chosenGroup}
                        sceneName={sceneNames.get(sourceKey(source))}
                      />
                    ))}
                  </ul>
                )}
              </section>
            );
          })}
        </div>
      </PageState>
    </div>
  );
}

function sourceKey(source: { kind: SourceKind; id: string }): string {
  return `${source.kind}:${source.id}`;
}

function scenesBySource(scenes: Scene[]): Map<string, string> {
  return new Map(scenes.map((scene) => [sourceKey(scene.source), scene.name]));
}

interface SourceRowProps {
  source: Source;
  group: string;
  sceneName?: string;
}

function SourceRow({ source, group, sceneName }: SourceRowProps) {
  const [failure, setFailure] = useState('');
  // The start of the line is what a narrow list shows. The artist tells two albums apart.
  const isAlbum = source.kind === 'album';
  return (
    <li className="source-row">
      <Art src={source.image} kind={source.kind} size="md" />
      <div className="source-text">
        <span className="source-title">
          <span className="source-name">{source.name}</span>
          {sceneName ? (
            <span className="tag-scene" title={`Already the scene ${sceneName}`}>
              Scene
            </span>
          ) : null}
        </span>
        <span className="card-meta">
          {isAlbum && source.subtitle ? `${source.subtitle} · ` : ''}
          {sectionLabel(source.category)} · <code>{source.id}</code>
          {!isAlbum && source.subtitle ? ` · ${source.subtitle}` : ''}
        </span>
        {failure ? (
          <span className="source-failure" role="alert">
            {failure}
          </span>
        ) : null}
      </div>
      <div className="source-actions">
        <PlayButton
          play={() => api.trySource(source.kind, source.id, group)}
          ariaLabel={`Play ${source.name}`}
          onFailure={setFailure}
        />
        <CopyButton
          label="Copy scene"
          ariaLabel={`Copy scene for ${source.name}`}
          iconOnly
          text={() => sceneYaml(newId(), source, group)}
        />
      </div>
    </li>
  );
}
