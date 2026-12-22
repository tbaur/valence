/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import type { Mock } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { App } from '@/App';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import type { Run, Scene, Source } from '@/api/types';
import { resetDataStore, useDataStore } from '@/store/dataStore';
import { GROUP, PLAYLIST, ROOMS, ROUTES, RUNS, SCENE, SOURCES, stubFetch } from './fixtures';

let writeText: Mock<(text: string) => Promise<void>>;

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
}

function rowOf(list: HTMLElement, name: string): HTMLElement {
  const row = within(list)
    .getAllByRole('listitem')
    .find((item) => item.querySelector('.row-title')?.textContent === name);
  if (!row) throw new Error(`No row named ${name}`);
  return row;
}

beforeEach(() => {
  resetDataStore();
  writeText = vi.fn(() => Promise.resolve());
  Object.defineProperty(navigator, 'clipboard', {
    value: { writeText },
    configurable: true,
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('Sidebar', () => {
  it('lists the groups and counts, and shows what is playing', async () => {
    stubFetch(ROUTES);
    renderAt('/playlists');
    const nav = await screen.findByRole('navigation', { name: 'Pages' });
    const house = await within(nav).findByRole('link', { name: /^House/ });
    expect(house).toHaveAttribute('href', '/groups/house');
    expect(house).toHaveTextContent('House4');
    expect(within(nav).getByRole('link', { name: /^Playlists/ })).toHaveTextContent('Playlists2');
    expect(within(nav).getByRole('link', { name: /^Grouping/ })).toHaveTextContent('Grouping2');
    const aside = screen.getByRole('complementary');
    expect(
      within(aside).getByRole('link', { name: 'Now playing in House: Station One' }),
    ).toHaveTextContent('Station One');
    const credit = await screen.findByRole('link', { name: 'Valence v1.0.0' });
    expect(credit).toHaveAttribute('href', 'https://github.com/tbaur/valence');
    expect(credit.parentElement).toHaveTextContent('Valence v1.0.0 / by tbaur');
  });
});

describe('Group', () => {
  it('opens the first group as the home page', async () => {
    stubFetch(ROUTES);
    renderAt('/');
    expect(await screen.findByRole('heading', { level: 1, name: 'House' })).toBeInTheDocument();
  });

  it('shows the primary order, the secondaries, and what each player is doing', async () => {
    stubFetch(ROUTES);
    renderAt('/groups/house');
    const primary = await screen.findByRole('list', {
      name: 'Primary, in order',
    });
    const zoneOne = rowOf(primary, 'Zone One');
    expect(zoneOne).toHaveTextContent('Not answering');
    expect(await within(zoneOne).findByText('Missing from the last scan')).toBeInTheDocument();

    const secondaries = screen.getByRole('list', { name: 'Secondaries' });
    expect(within(secondaries).getAllByRole('listitem')).toHaveLength(3);
    expect(rowOf(secondaries, 'Zone Two')).toHaveTextContent('Primary now');
    expect(rowOf(secondaries, 'Zone Three')).toHaveTextContent('Follows Zone Six');
    const added = rowOf(secondaries, 'Zone Five');
    expect(added).toHaveTextContent('Added by an action · Not found on the network');
    expect(added).toHaveTextContent('In the group');
  });

  it('shows what is playing on the primary', async () => {
    stubFetch(ROUTES);
    renderAt('/groups/house');
    const main = await screen.findByRole('main');
    const card = await within(main).findByLabelText('Now playing');
    expect(card).toHaveTextContent('Station One');
    expect(card).toHaveTextContent('AppleMusic · on Zone Two');
  });

  it('marks a backup primary that is in the group today as a secondary', async () => {
    stubFetch({
      ...ROUTES,
      '/v1/groups': [{ ...GROUP, leaders: ['Zone One', 'Zone Five'] }],
    });
    renderAt('/groups/house');
    const primary = await screen.findByRole('list', {
      name: 'Primary, in order',
    });
    expect(rowOf(primary, 'Zone Five')).toHaveTextContent('Secondary now');
  });

  it('lists other players and its scenes, and no activity', async () => {
    stubFetch(ROUTES);
    renderAt('/groups/house');
    const others = await screen.findByRole('list', { name: 'Other players' });
    expect(within(others).getByText('Zone Six')).toBeInTheDocument();
    const scenes = await screen.findByRole('list', {
      name: 'Scenes in this group',
    });
    expect(scenes).toHaveClass('scene-list');
    expect(within(scenes).getByRole('link', { name: /Winter Mix/ })).toHaveAttribute(
      'href',
      '/scenes/k7m2q9xw',
    );
    expect(within(scenes).getByRole('link', { name: /Gone/ })).toHaveTextContent('Needs attention');
    expect(screen.queryByRole('region', { name: 'Recent activity' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Refresh status' })).not.toBeInTheDocument();
  });

  it('scrolls the scene list instead of dropping scenes past the tenth', async () => {
    const many = Array.from({ length: 11 }, (_, index) => ({
      ...SCENE,
      id: `scene-${index}`,
      name: `Scene ${index}`,
    }));
    stubFetch({ ...ROUTES, '/v1/scenes': many });
    renderAt('/groups/house');
    const scenes = await screen.findByRole('list', { name: 'Scenes in this group' });
    expect(scenes).toHaveClass('scene-list');
    expect(within(scenes).getAllByRole('listitem')).toHaveLength(11);
  });

  it('scans the network when asked', async () => {
    const fetch = stubFetch({ ...ROUTES, '/v1/rooms/scan': ROOMS });
    renderAt('/groups/house');
    fireEvent.click(await screen.findByRole('button', { name: 'Find players' }));
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        '/v1/rooms/scan',
        expect.objectContaining({ method: 'POST' }),
      );
    });
    // A room that was found again is in the group and in its scenes, too.
    const after = fetch.mock.calls.map(([url]) => url);
    await waitFor(() => {
      const since = fetch.mock.calls.map(([url]) => url).slice(after.indexOf('/v1/rooms/scan'));
      expect(since).toEqual(expect.arrayContaining(['/v1/groups', '/v1/scenes']));
    });
  });

  it('goes home when the group is not in the config', async () => {
    stubFetch(ROUTES);
    renderAt('/groups/nowhere');
    expect(await screen.findByRole('heading', { level: 1, name: 'House' })).toBeInTheDocument();
  });
});

describe('Scenes', () => {
  it('lists playlist scenes with their problems and copies the play link', async () => {
    stubFetch(ROUTES);
    renderAt('/playlists');
    const list = await screen.findByRole('list', { name: 'Playlists' });
    expect(
      within(list).getByText('The playlist p.ZZZZZZZZZZ9 is not in the library.'),
    ).toBeInTheDocument();
    const row = rowOf(list, 'Winter Mix');
    fireEvent.click(within(row).getByRole('button', { name: 'Copy link for Winter Mix' }));
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/v1/play/k7m2q9xw`);
    });
    expect(await within(row).findByRole('button', { name: 'Copied' })).toBeInTheDocument();
  });

  it('filters by name', async () => {
    stubFetch(ROUTES);
    renderAt('/playlists');
    fireEvent.change(await screen.findByRole('searchbox', { name: 'Search scenes' }), {
      target: { value: 'gone' },
    });
    expect(screen.getByText('1 of 2')).toBeInTheDocument();
    expect(
      within(screen.getByRole('list', { name: 'Playlists' })).getAllByRole('listitem'),
    ).toHaveLength(1);
  });

  it('says when there are no station scenes', async () => {
    stubFetch(ROUTES);
    renderAt('/stations');
    expect(
      await screen.findByText('No station scenes yet. Copy one from Sources.'),
    ).toBeInTheDocument();
  });

  it('lists an album scene and shows its id after the album name is gone', async () => {
    const album = {
      ...SCENE,
      id: 'a3b4c5d6',
      name: 'Album One',
      source: { kind: 'album' as const, id: 'l.0000001' },
      source_name: '',
      source_image: '',
      shuffle: false,
      repeat: 'off' as const,
    };
    stubFetch({ ...ROUTES, '/v1/scenes': [SCENE, album] });
    renderAt('/albums');
    const list = await screen.findByRole('list', { name: 'Albums' });
    expect(within(list).getByText('Album One')).toBeInTheDocument();
    expect(within(list).getByText(/In order/)).toBeInTheDocument();
    cleanup();
    resetDataStore();
    stubFetch({ ...ROUTES, '/v1/scenes': [SCENE, album] });
    renderAt('/scenes/a3b4c5d6');
    expect(await screen.findByRole('heading', { level: 1, name: 'Album One' })).toBeInTheDocument();
    expect(screen.getByRole('navigation', { name: 'Breadcrumb' })).toHaveTextContent('Albums');
    expect(screen.getByText(/l\.0000001 · plays in/)).toBeInTheDocument();
    expect(screen.queryByText('Not in the library')).not.toBeInTheDocument();
  });

  it('shows the error when Valence fails', async () => {
    stubFetch({});
    renderAt('/');
    expect(await screen.findByRole('alert')).toHaveTextContent('Not here.');
  });
});

describe('Scene', () => {
  it('shows the settings and the Shortcut link', async () => {
    stubFetch(ROUTES);
    renderAt('/scenes/k7m2q9xw');
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Winter Mix' }),
    ).toBeInTheDocument();
    const trail = screen.getByRole('navigation', { name: 'Breadcrumb' });
    expect(trail).toHaveTextContent('ScenesPlaylistsWinter Mix');
    expect(within(trail).getByRole('link', { name: 'Playlists' })).toHaveAttribute(
      'href',
      '/playlists',
    );
    const nav = screen.getByRole('navigation', { name: 'Pages' });
    expect(within(nav).getByRole('link', { name: /^Playlists/ })).toHaveClass('is-within');
    expect(within(nav).getByRole('link', { name: /^Stations/ })).not.toHaveClass('is-within');
    const settings = screen.getByRole('region', { name: 'Settings' });
    expect(within(settings).getByRole('link', { name: 'House' })).toHaveAttribute(
      'href',
      '/groups/house',
    );
    expect(settings).toHaveTextContent('ShuffleOn');
    expect(settings).toHaveTextContent('RepeatThe whole queue');
    fireEvent.click(screen.getByRole('button', { name: 'Copy Shortcut link' }));
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/v1/play/k7m2q9xw`);
    });
  });

  it('plays the scene', async () => {
    const played = { ...RUNS[0], ok: true, message: 'Winter Mix is playing.' };
    const fetch = stubFetch({ ...ROUTES, '/v1/play/k7m2q9xw': played });
    renderAt('/scenes/k7m2q9xw');
    const play = await screen.findByRole('button', { name: 'Play Winter Mix' });
    const runReads = () => fetch.mock.calls.filter(([url]) => url === '/v1/runs').length;
    const before = runReads();
    fireEvent.click(play);
    expect(await screen.findByRole('button', { name: 'Play Winter Mix' })).toHaveTextContent(
      'Playing',
    );
    expect(fetch).toHaveBeenCalledWith(
      '/v1/play/k7m2q9xw',
      expect.objectContaining({ method: 'POST' }),
    );
    await waitFor(() => {
      expect(runReads()).toBeGreaterThan(before);
    });
  });

  it('shows why a play failed', async () => {
    stubFetch(ROUTES);
    renderAt('/scenes/k7m2q9xw');
    fireEvent.click(await screen.findByRole('button', { name: 'Play Winter Mix' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Not here.');
  });

  it('shows a live check result', async () => {
    stubFetch({
      ...ROUTES,
      '/v1/scenes/k7m2q9xw/check': {
        ok: false,
        problems: ['Zone Four is in a fixed group'],
        notes: [],
        group: GROUP,
      },
    });
    renderAt('/scenes/k7m2q9xw');
    const health = await screen.findByRole('region', { name: 'Ready to play' });
    expect(health).toHaveTextContent('From the last read of the players and the library.');
    fireEvent.click(within(health).getByRole('button', { name: 'Check' }));
    expect(await within(health).findByText('Zone Four is in a fixed group')).toBeInTheDocument();
    expect(health).toHaveTextContent('Needs attentionChecked live.');
  });

  it('says when Apple Music has not been checked', async () => {
    stubFetch({
      ...ROUTES,
      '/v1/scenes': [
        {
          ...SCENE,
          catalog_loaded: false,
          healthy: false,
          problems: ['Apple Music could not be read, so the source was not checked.'],
        },
      ],
    });
    renderAt('/scenes/k7m2q9xw');
    const health = await screen.findByRole('region', { name: 'Ready to play' });
    expect(health).toHaveTextContent('Apple Music has not been checked yet.');
    expect(health).toHaveTextContent('Needs attention');
  });

  it('goes back to the list when the scene is not in the config', async () => {
    stubFetch(ROUTES);
    renderAt('/scenes/zzzzzzzz');
    expect(await screen.findByRole('heading', { level: 1, name: 'Playlists' })).toBeInTheDocument();
  });
});

describe('Sources', () => {
  it('shows playlists, albums, and stations, and one search filters all three', async () => {
    stubFetch(ROUTES);
    renderAt('/sources');
    const playlists = await screen.findByRole('region', { name: /Playlists/ });
    const albums = screen.getByRole('region', { name: /Albums/ });
    const stations = screen.getByRole('region', { name: /Stations/ });
    expect(within(playlists).getByText('Playlist A')).toBeInTheDocument();
    expect(within(albums).getByText('Album One')).toBeInTheDocument();
    expect(within(stations).getByText('Station One')).toBeInTheDocument();
    expect(await within(playlists).findByTitle('Already the scene Winter Mix')).toBeInTheDocument();
    fireEvent.change(screen.getByRole('searchbox'), {
      target: { value: 'playlist' },
    });
    expect(within(albums).getByText('No albums match.')).toBeInTheDocument();
    expect(within(albums).getByText('0 of 1')).toBeInTheDocument();
    expect(within(stations).getByText('No stations match.')).toBeInTheDocument();
    expect(within(stations).getByText('0 of 1')).toBeInTheDocument();
  });

  it('plays a source in the group, and shows why when it fails', async () => {
    const fetch = stubFetch({
      ...ROUTES,
      '/v1/try/playlist/p.AAAAAAAAAA1': RUNS[0],
    });
    renderAt('/sources');
    fireEvent.click(await screen.findByRole('button', { name: 'Play Playlist A' }));
    expect(await screen.findByRole('button', { name: 'Play Playlist A' })).toHaveTextContent(
      'Playing',
    );
    const call = fetch.mock.calls.find(([url]) => url.startsWith('/v1/try/'));
    expect(call).toEqual([
      '/v1/try/playlist/p.AAAAAAAAAA1?group=house',
      expect.objectContaining({ method: 'POST' }),
    ]);
    fireEvent.click(screen.getByRole('button', { name: 'Play Station One' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Not here.');
  });

  it('widens the list that was clicked, starting with stations', async () => {
    stubFetch(ROUTES);
    renderAt('/sources');
    const playlists = await screen.findByRole('button', { name: /^Playlists/ });
    const stations = screen.getByRole('button', { name: /^Stations/ });
    expect(stations).toHaveAttribute('aria-pressed', 'true');
    expect(playlists).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(playlists);
    expect(playlists).toHaveAttribute('aria-pressed', 'true');
    expect(stations).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(within(screen.getByRole('region', { name: /Albums/ })).getByText('Album One'));
    expect(screen.getByRole('button', { name: /^Albums/ })).toHaveAttribute('aria-pressed', 'true');
  });

  it('shows the copy state on an icon-only button', async () => {
    stubFetch(ROUTES);
    renderAt('/sources');
    const copy = await screen.findByRole('button', { name: 'Copy scene for Playlist A' });
    expect(copy).toHaveAttribute('title', 'Copy scene');
    fireEvent.click(copy);
    expect(await screen.findByRole('button', { name: 'Copied' })).toHaveAttribute(
      'title',
      'Copied',
    );
  });

  it('copies a scene block with a fresh id', async () => {
    stubFetch(ROUTES);
    renderAt('/sources');
    fireEvent.click(await screen.findByRole('button', { name: 'Copy scene for Playlist A' }));
    await waitFor(() => {
      expect(writeText).toHaveBeenCalled();
    });
    const yaml = writeText.mock.calls[0]?.[0];
    expect(yaml).toMatch(/^ {2}[a-z2-9]{8}:\n {4}name: "Playlist A"\n {4}group: house\n/);
    const albums = screen.getByRole('region', { name: /Albums/ });
    fireEvent.click(within(albums).getByRole('button', { name: /^Copy scene for / }));
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledTimes(2);
    });
    const albumYaml = writeText.mock.calls[1]?.[0];
    expect(albumYaml).toContain('source: { kind: album, id: l.0000001 }');
    expect(albumYaml).toContain('shuffle: false');
    expect(albumYaml).toContain('repeat: off');
  });

  it('offers to read again only once the first read is done', async () => {
    const answered = stubFetch(ROUTES);
    let answer: () => void = () => undefined;
    const slow = new Promise<void>((resolve) => {
      answer = resolve;
    });
    vi.stubGlobal('fetch', async (input: string, init?: RequestInit) => {
      if (input === '/v1/sources') await slow;
      return answered(input, init);
    });
    renderAt('/sources');
    const again = await screen.findByRole('button', { name: 'Read again' });
    expect(again).toBeDisabled();
    answer();
    await waitFor(() => {
      expect(again).toBeEnabled();
    });
  });

  it('warns when some sections could not be read', async () => {
    stubFetch({
      ...ROUTES,
      '/v1/sources': { ...SOURCES, failed_sections: ['featured'] },
    });
    renderAt('/sources');
    expect(await screen.findByText(/^Could not read featured radio/)).toBeInTheDocument();
  });
});

describe('Shortcuts guide', () => {
  it('fills in the link of the scene it was opened for', async () => {
    stubFetch(ROUTES);
    renderAt('/shortcuts?for=k7m2q9xw');
    const mock = await screen.findByRole('figure', { name: 'The Winter Mix Shortcut' });
    expect(mock).toHaveTextContent(`${window.location.origin}/v1/play/k7m2q9xw`);
    expect(mock).toHaveTextContent('Method POST');
    expect(mock).toHaveTextContent('Run Valence: Capture Notification');
    expect(
      screen.getByRole('img', { name: 'Notification: Winter Mix is no longer in your library.' }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Valence: Capture Notification' }));
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith('Valence: Capture Notification');
    });
  });

  it('switches to an action', async () => {
    stubFetch(ROUTES);
    renderAt('/shortcuts');
    fireEvent.change(await screen.findByRole('combobox', { name: 'Show the Shortcut for' }), {
      target: { value: 'a2d3z4f5' },
    });
    const mock = await screen.findByRole('figure', { name: 'The Add Zone Five Shortcut' });
    expect(mock).toHaveTextContent(`${window.location.origin}/v1/actions/a2d3z4f5`);
  });

  it('is linked from the scene page', async () => {
    stubFetch(ROUTES);
    renderAt('/scenes/k7m2q9xw');
    const shortcut = await screen.findByRole('region', { name: 'Shortcut' });
    expect(within(shortcut).getByRole('link', { name: 'Shortcuts' })).toHaveAttribute(
      'href',
      '/shortcuts?for=k7m2q9xw',
    );
  });
});

describe('Actions, activity, and config', () => {
  it('groups actions by group and copies a link', async () => {
    stubFetch(ROUTES);
    renderAt('/actions');
    const onHouse = await screen.findByRole('region', { name: 'On House' });
    const row = rowOf(onHouse, 'Add Zone Five');
    expect(row).toHaveTextContent(
      'Adds players to the group until stop all, break all, or a remove action. Zone Five.',
    );
    fireEvent.click(within(row).getByRole('button', { name: 'Copy link for Add Zone Five' }));
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/v1/actions/a2d3z4f5`);
    });
    const everyPlayer = screen.getByRole('region', { name: 'Every player' });
    expect(within(everyPlayer).getByText('Stop all')).toBeInTheDocument();
  });

  it('says when a copy fails', async () => {
    stubFetch(ROUTES);
    writeText.mockRejectedValue(new Error('denied'));
    renderAt('/actions');
    const row = rowOf(await screen.findByRole('region', { name: 'Every player' }), 'Stop all');
    fireEvent.click(within(row).getByRole('button', { name: 'Copy link for Stop all' }));
    expect(await within(row).findByRole('button', { name: 'Copy failed' })).toBeInTheDocument();
  });

  it('lists runs with their steps', async () => {
    stubFetch(ROUTES);
    renderAt('/activity');
    expect(await screen.findByRole('heading', { level: 1, name: 'Activity' })).toBeInTheDocument();
    expect(await screen.findByText('Winter Mix did not start playing.')).toBeInTheDocument();
    expect(screen.getByText('Failed')).toBeInTheDocument();
    expect(screen.getByText('Zone One did not start playing')).toBeInTheDocument();
    expect(screen.getByText(/not answering: Zone Four/)).toBeInTheDocument();
    expect(screen.getByText(/Latency: 5\.4 sec/)).toBeInTheDocument();
  });

  it('runs a tap again without opening the row', async () => {
    const fetch = stubFetch({
      ...ROUTES,
      '/v1/play/k7m2q9xw': { ...RUNS[0], ok: true, message: 'Playing again.' },
    });
    renderAt('/activity');
    const again = await screen.findByRole('button', { name: 'Run again Winter Mix' });
    const row = again.closest('li');
    if (!row) throw new Error('No row for Winter Mix');
    const details = row.querySelector('details');
    fireEvent.click(again);
    expect(
      await within(row).findByRole('button', { name: 'Run again Winter Mix' }),
    ).toHaveTextContent('Ran');
    expect(details).not.toHaveProperty('open', true);
    expect(fetch).toHaveBeenCalledWith(
      '/v1/play/k7m2q9xw',
      expect.objectContaining({ method: 'POST' }),
    );
  });

  it('runs an action and a sources play again', async () => {
    const action = {
      ...RUNS[0],
      kind: 'action',
      target_id: 's2t3p4q5',
      name: 'Stop all',
      request_id: 'act1',
      message: 'Stopped.',
    };
    const tried = {
      ...RUNS[0],
      kind: 'try',
      target_id: 'p.AAAAAAAAAA1',
      name: 'Try Playlist A',
      request_id: 'try1',
      message: 'Playing.',
      group: 'house',
      source_kind: 'playlist',
      ok: true,
    };
    const fetch = stubFetch({
      ...ROUTES,
      '/v1/runs': [action, tried],
      '/v1/actions/s2t3p4q5': action,
      '/v1/try/playlist/p.AAAAAAAAAA1?group=house': tried,
    });
    renderAt('/activity');
    fireEvent.click(await screen.findByRole('button', { name: 'Run again Stop all' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Run again Try Playlist A' }));
    await screen.findByRole('button', { name: 'Run again Try Playlist A' });
    expect(fetch).toHaveBeenCalledWith(
      '/v1/actions/s2t3p4q5',
      expect.objectContaining({ method: 'POST' }),
    );
    expect(fetch).toHaveBeenCalledWith(
      '/v1/try/playlist/p.AAAAAAAAAA1?group=house',
      expect.objectContaining({ method: 'POST' }),
    );
  });

  it('shows why running again failed', async () => {
    stubFetch(ROUTES);
    renderAt('/activity');
    fireEvent.click(await screen.findByRole('button', { name: 'Run again Winter Mix' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Not here.');
  });

  it('shows the config as Valence loaded it, and what needs attention', async () => {
    stubFetch(ROUTES);
    renderAt('/config');
    const loaded = await screen.findByRole('region', {
      name: 'Loaded config',
    });
    expect(loaded).toHaveTextContent('leaders: [Zone One]');
    expect(loaded).toHaveTextContent('k7m2q9xw:');
    const attention = screen.getByRole('region', { name: 'Needs attention' });
    expect(within(attention).getByText('Gone')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Copy YAML' }));
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith(expect.stringMatching(/^groups:\n/));
    });
  });
});

describe('When a read fails or is slow', () => {
  const without = (...paths: string[]) =>
    Object.fromEntries(Object.entries(ROUTES).filter(([path]) => !paths.includes(path)));

  it('says why the group page has no scenes or other players', async () => {
    stubFetch(without('/v1/scenes', '/v1/rooms'));
    renderAt('/groups/house');
    const scenes = await screen.findByRole('region', { name: 'Scenes' });
    expect(scenes).toHaveTextContent('Not here.');
    expect(scenes).not.toHaveTextContent('No scenes play in this group yet.');
    const others = screen.getByRole('region', { name: 'Other players' });
    expect(others).toHaveTextContent('Not here.');
    expect(others).not.toHaveTextContent('Loading…');
  });

  it('says why a scene has no recent activity', async () => {
    stubFetch(without('/v1/runs'));
    renderAt('/scenes/k7m2q9xw');
    const recent = await screen.findByRole('region', { name: 'Recent activity' });
    expect(recent).toHaveTextContent('Not here.');
    expect(recent).not.toHaveTextContent('This scene has not run yet.');
  });

  it.each([
    ['/config', '/v1/config'],
    ['/shortcuts', '/v1/actions'],
  ])('stops loading %s once a read has failed', async (path, read) => {
    stubFetch(without(read));
    renderAt(path);
    expect(await screen.findByRole('alert')).toHaveTextContent('Not here.');
    expect(screen.queryByText('Loading…')).not.toBeInTheDocument();
  });

  it('does not call a list empty before it is read', async () => {
    const answered = stubFetch(ROUTES);
    vi.stubGlobal('fetch', (input: string, init?: RequestInit) =>
      ['/v1/scenes', '/v1/runs'].includes(input)
        ? new Promise(() => undefined)
        : answered(input, init),
    );
    renderAt('/groups/house');
    const scenes = await screen.findByRole('region', { name: 'Scenes' });
    expect(scenes).toHaveTextContent('Loading…');
    expect(scenes).not.toHaveTextContent('No scenes play in this group yet.');
  });

  it('claims nothing about a group before it is read', async () => {
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(new Promise(() => undefined)));
    renderAt('/groups/house');
    expect(await screen.findByText('Loading…')).toBeInTheDocument();
    expect(screen.queryByText(/players/)).not.toBeInTheDocument();
  });
});

describe('After a tap', () => {
  it('shows what plays now, without a reload', async () => {
    const idle = { ...GROUP, leader: '', playing: false, now_playing: null };
    const routes: Record<string, unknown> = {
      ...ROUTES,
      '/v1/groups': [idle],
      '/v1/play/k7m2q9xw': { ...RUNS[0], ok: true },
    };
    stubFetch(routes);
    renderAt('/scenes/k7m2q9xw');
    const play = await screen.findByRole('button', { name: 'Play Winter Mix' });
    expect(screen.queryByRole('link', { name: /^Now playing/ })).toBeNull();
    routes['/v1/groups'] = [GROUP];
    fireEvent.click(play);
    expect(
      await screen.findByRole('link', { name: 'Now playing in House: Station One' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('Play Winter Mix: Playing');
  });

  it('reads the players again after a tap that failed, too', async () => {
    const fetch = stubFetch(ROUTES);
    renderAt('/scenes/k7m2q9xw');
    const play = await screen.findByRole('button', { name: 'Play Winter Mix' });
    const reads = () => fetch.mock.calls.filter(([url]) => url === '/v1/groups').length;
    const before = reads();
    fireEvent.click(play);
    await waitFor(() => {
      expect(reads()).toBe(before + 1);
    });
  });

  it('reads the players again when somebody comes back to the tab', async () => {
    const fetch = stubFetch(ROUTES);
    renderAt('/groups/house');
    await screen.findByRole('list', { name: 'Secondaries' });
    const reads = (path: string) => fetch.mock.calls.filter(([url]) => url === path).length;
    const [groups, runs] = [reads('/v1/groups'), reads('/v1/runs')];
    const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
    document.dispatchEvent(new Event('visibilitychange'));
    expect(reads('/v1/groups')).toBe(groups);
    visibility.mockReturnValue('visible');
    document.dispatchEvent(new Event('visibilitychange'));
    expect(reads('/v1/groups')).toBe(groups + 1);
    // No page has asked for the taps yet, so nothing reads them.
    expect(reads('/v1/runs')).toBe(runs);
    visibility.mockRestore();
    await screen.findByRole('list', { name: 'Secondaries' });
  });

  it('keeps a page that stays open current', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const routes: Record<string, unknown> = { ...ROUTES };
    const fetch = stubFetch(routes);
    renderAt('/groups/house');
    await screen.findByRole('list', { name: 'Secondaries' });
    const reads = () => fetch.mock.calls.filter(([url]) => url === '/v1/groups').length;
    const before = reads();
    const playing = { ...GROUP.now_playing, title: 'Another track' };
    routes['/v1/groups'] = [{ ...GROUP, now_playing: playing }];
    await vi.advanceTimersByTimeAsync(20_000);
    expect(reads()).toBe(before + 1);
    expect(
      await screen.findByRole('link', { name: 'Now playing in House: Another track' }),
    ).toBeInTheDocument();
    // Nobody looks at a page in the background.
    const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
    await vi.advanceTimersByTimeAsync(60_000);
    expect(reads()).toBe(before + 1);
    visibility.mockRestore();
    vi.useRealTimers();
  });

  it('runs an action from its page, and says why when it fails', async () => {
    const fetch = stubFetch({ ...ROUTES, '/v1/actions/s2t3p4q5': { ...RUNS[0], ok: true } });
    renderAt('/actions');
    const row = rowOf(await screen.findByRole('region', { name: 'Every player' }), 'Stop all');
    fireEvent.click(within(row).getByRole('button', { name: 'Run Stop all' }));
    await waitFor(() => {
      expect(within(row).getByRole('button', { name: 'Run Stop all' })).toHaveTextContent('Done');
    });
    expect(fetch).toHaveBeenCalledWith(
      '/v1/actions/s2t3p4q5',
      expect.objectContaining({ method: 'POST' }),
    );
    fireEvent.click(screen.getByRole('button', { name: 'Run Add Zone Five' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Not here.');
  });
});

describe('A newcomer', () => {
  it('is told when there was no player to ask', async () => {
    const none = { sources: [], failed_sections: [], cut_sections: [], has_players: false };
    const fetch = stubFetch({
      ...ROUTES,
      '/v1/sources': none,
      '/v1/sources/refresh': SOURCES,
    });
    renderAt('/sources');
    expect(await screen.findByText(/^Valence has found no players\./)).toBeInTheDocument();
    // Found by its role, because the page is held out of sight until every read has answered.
    fireEvent.click(await screen.findByRole('button', { name: 'Read again' }));
    expect(await screen.findByText('Playlist A')).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledWith(
      '/v1/sources/refresh',
      expect.objectContaining({ method: 'POST' }),
    );
  });

  it('is told when the players have no music service', async () => {
    stubFetch({ ...ROUTES, '/v1/sources': { ...SOURCES, sources: [] } });
    renderAt('/sources');
    expect(await screen.findByText(/signed in to Apple Music/)).toBeInTheDocument();
  });

  it('is told when a list is longer than what is shown', async () => {
    stubFetch({ ...ROUTES, '/v1/sources': { ...SOURCES, cut_sections: ['library'] } });
    renderAt('/sources');
    expect(await screen.findByText(/^Not everything in your library is shown/)).toBeInTheDocument();
  });

  it('picks a group by its title', async () => {
    const second = { ...GROUP, key: 'group-two' };
    stubFetch({ ...ROUTES, '/v1/groups': [GROUP, second] });
    renderAt('/sources');
    expect(await screen.findByRole('option', { name: 'Group two' })).toHaveValue('group-two');
  });
});

describe('Names for each page', () => {
  it.each([
    ['/groups/house', 'House'],
    ['/scenes/k7m2q9xw', 'Winter Mix'],
    ['/activity', 'Activity'],
  ])('gives %s one main heading, and leaves the tab title alone', async (path, title) => {
    document.title = 'Valence';
    stubFetch(ROUTES);
    renderAt(path);
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent(title);
    expect(document.title).toBe('Valence');
  });

  it('brings the open page into view in the menu', async () => {
    stubFetch(ROUTES);
    const box = vi.spyOn(Element.prototype, 'getBoundingClientRect');
    box.mockImplementation(function (this: Element) {
      const isItem = this.getAttribute('aria-current') === 'page';
      return new DOMRect(isItem ? 500 : 0, 0, isItem ? 80 : 300, 40);
    });
    renderAt('/activity');
    const nav = await screen.findByRole('navigation', { name: 'Pages' });
    // The item's middle, 540, is 390 to the right of the menu's middle, 150.
    expect(nav.scrollLeft).toBeGreaterThanOrEqual(390);
    box.mockRestore();
  });
});

describe('The order of answers', () => {
  it('keeps the newer answer when an older one comes late', async () => {
    const { load } = useDataStore.getState();
    let answerOld: (runs: Run[]) => void = () => undefined;
    const old = load('runs', () => new Promise<Run[]>((resolve) => (answerOld = resolve)));
    await load('runs', () => Promise.resolve(RUNS));
    expect(useDataStore.getState().slots.runs).toMatchObject({ data: RUNS, isLoading: false });
    answerOld([]);
    await old;
    expect(useDataStore.getState().slots.runs).toMatchObject({ data: RUNS, isLoading: false });
  });

  it('shows an older answer while a newer read is still going', async () => {
    const { load } = useDataStore.getState();
    const first = load('runs', () => Promise.resolve(RUNS));
    void load('runs', () => new Promise<Run[]>(() => undefined));
    await first;
    expect(useDataStore.getState().slots.runs).toMatchObject({ data: RUNS, isLoading: true });
  });
});

describe('Buttons that change for a moment', () => {
  it('go back to what they were', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    stubFetch({ ...ROUTES, '/v1/play/k7m2q9xw': { ...RUNS[0], ok: true } });
    renderAt('/scenes/k7m2q9xw');
    const play = await screen.findByRole('button', { name: 'Play Winter Mix' });
    fireEvent.click(play);
    fireEvent.click(screen.getByRole('button', { name: 'Copy Shortcut link' }));
    await waitFor(() => {
      expect(play).toHaveTextContent('Playing');
    });
    expect(await screen.findByRole('button', { name: 'Copied' })).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(4000));
    expect(play).toHaveTextContent('Play');
    expect(play).not.toHaveTextContent('Playing');
    expect(screen.getByRole('button', { name: 'Copy Shortcut link' })).toBeInTheDocument();
    vi.useRealTimers();
  });
});

describe('What else a page can say', () => {
  it('names a room that a scene would leave out, and still says ready', async () => {
    const note = 'Zone Four does not answer, so it would be left out.';
    const group = { ...GROUP, next_leader: 'Zone One' };
    const check = { ok: true, problems: [], notes: [note], group };
    stubFetch({ ...ROUTES, '/v1/scenes/k7m2q9xw/check': check });
    renderAt('/scenes/k7m2q9xw');
    const health = await screen.findByRole('region', { name: 'Ready to play' });
    fireEvent.click(within(health).getByRole('button', { name: 'Check' }));
    expect(await within(health).findByText(note)).toBeInTheDocument();
    expect(within(health).getAllByText('Ready')).toHaveLength(2);
  });

  it('says where a missing station is missing from', async () => {
    const station: Scene = {
      ...SCENE,
      id: 's7a2m3n4',
      source: { kind: 'station', id: 'ra.1' },
      source_name: '',
    };
    stubFetch({ ...ROUTES, '/v1/scenes': [station] });
    renderAt('/scenes/s7a2m3n4');
    expect(await screen.findByText(/^Not in Apple Music radio · plays in/)).toBeInTheDocument();
  });

  it('shows the text that Apple Music has for a source, and its id', async () => {
    const described: Source = { ...PLAYLIST, subtitle: 'For a quiet evening' };
    const plain: Source = { ...PLAYLIST, id: 'p.BBBBBBBBBB2', name: 'My Own List' };
    const album: Source = {
      ...PLAYLIST,
      kind: 'album',
      id: 'l.0000001',
      name: 'Album One',
      subtitle: 'Artist A',
    };
    stubFetch({ ...ROUTES, '/v1/sources': { ...SOURCES, sources: [described, album, plain] } });
    renderAt('/sources');
    const row = (await screen.findByText('Album One')).closest('li');
    expect(row).toHaveTextContent(/^Album OneArtist A · l.0000001/);
    const playlist = screen.getByText('Playlist A').closest('li');
    expect(playlist).toHaveTextContent(/^Playlist ASceneFor a quiet evening · p.AAAAAAAAAA1/);
    const own = screen.getByText('My Own List').closest('li');
    expect(own).toHaveTextContent(/^My Own Listp.BBBBBBBBBB2/);
  });

  it('shows only music that plays, also when it has no title', async () => {
    const untitled = { title: '', subtitle: '', service: '', image: '' };
    stubFetch({
      ...ROUTES,
      '/v1/groups': [
        { ...GROUP, now_playing: untitled },
        { ...GROUP, key: 'group-two', playing: false },
      ],
    });
    renderAt('/groups/house');
    const card = await screen.findByRole('region', { name: 'Now playing' });
    expect(card).toHaveTextContent('Unknown title');
    expect(screen.getAllByRole('link', { name: /^Now playing in/ })).toHaveLength(1);
    const link = screen.getByRole('link', { name: 'Now playing in House: Unknown title' });
    expect(link).toHaveTextContent('Unknown title');
    fireEvent.click(screen.getByRole('link', { name: /^Group two/ }));
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent('Group two');
    expect(screen.queryByRole('region', { name: 'Now playing' })).not.toBeInTheDocument();
  });

  it('shows why a check could not be made', async () => {
    stubFetch(ROUTES);
    renderAt('/scenes/k7m2q9xw');
    const health = await screen.findByRole('region', { name: 'Ready to play' });
    fireEvent.click(within(health).getByRole('button', { name: 'Check' }));
    expect(await within(health).findByText('Not here.')).toBeInTheDocument();
  });

  it('names the next primary after a check that found nothing wrong', async () => {
    const check = {
      ok: true,
      problems: [],
      notes: [],
      group: { ...GROUP, next_leader: 'Zone One' },
    };
    stubFetch({ ...ROUTES, '/v1/scenes/k7m2q9xw/check': check });
    renderAt('/scenes/k7m2q9xw');
    const health = await screen.findByRole('region', { name: 'Ready to play' });
    fireEvent.click(within(health).getByRole('button', { name: 'Check' }));
    expect(
      await within(health).findByText('Checked live. Zone One would be the primary.'),
    ).toBeInTheDocument();
  });

  it('says that a playlist is gone', async () => {
    stubFetch(ROUTES);
    renderAt('/scenes/g5h6j7k8');
    expect(await screen.findByText(/^Not in the library · plays in/)).toBeInTheDocument();
  });

  it('plays a source in the group that was picked', async () => {
    const fetch = stubFetch({
      ...ROUTES,
      '/v1/groups': [GROUP, { ...GROUP, key: 'group-two' }],
      '/v1/try/playlist/p.AAAAAAAAAA1': RUNS[0],
    });
    renderAt('/sources');
    const picker = await screen.findByRole('combobox', { name: 'Group to play in and copy to' });
    fireEvent.change(picker, { target: { value: 'group-two' } });
    fireEvent.click(screen.getByRole('button', { name: 'Play Playlist A' }));
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        '/v1/try/playlist/p.AAAAAAAAAA1?group=group-two',
        expect.anything(),
      );
    });
  });

  it('reads the taps again when asked', async () => {
    const fetch = stubFetch(ROUTES);
    renderAt('/activity');
    const refresh = await screen.findByRole('button', { name: 'Refresh' });
    const reads = () => fetch.mock.calls.filter(([url]) => url === '/v1/runs').length;
    const before = reads();
    fireEvent.click(refresh);
    expect(reads()).toBe(before + 1);
    await waitFor(() => {
      expect(refresh).toBeEnabled();
    });
  });

  it('opens on the playlists when the config has no groups', async () => {
    stubFetch({ ...ROUTES, '/v1/groups': [] });
    renderAt('/');
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent('Playlists');
    expect(screen.getByText('No groups')).toBeInTheDocument();
  });

  it('guides to a group action and an album with the words they fail with', async () => {
    const album = {
      ...SCENE,
      id: 'a3b4c5d6',
      name: 'Album One',
      source: { kind: 'album' as const, id: 'l.0000001' },
    };
    const station = {
      ...SCENE,
      id: 's7a2m3n4',
      name: 'Station One',
      source: { kind: 'station' as const, id: 'ra.1' },
    };
    stubFetch({ ...ROUTES, '/v1/scenes': [album, station] });
    renderAt('/shortcuts?for=a3b4c5d6');
    const sample = (text: string) => screen.findByRole('img', { name: `Notification: ${text}` });
    await sample('No album play link has been read yet, so Album One cannot play.');
    const picker = screen.getByRole('combobox', { name: 'Show the Shortcut for' });
    fireEvent.change(picker, { target: { value: 's7a2m3n4' } });
    await sample('Station One is no longer in Apple Music radio.');
    fireEvent.change(picker, { target: { value: 's2t3p4q5' } });
    await sample('No player answered.');
  });
});

describe('Error boundary', () => {
  it('shows a reload when a page fails to render', () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined);

    function Boom(): never {
      throw new Error('boom');
    }

    render(
      <ErrorBoundary>
        <Boom />
      </ErrorBoundary>,
    );
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Something went wrong while showing this page.',
    );
  });
});
