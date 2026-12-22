/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { useEffect, useState } from 'react';
import { ApiError } from '@/api/client';
import { Icon, type IconName } from '@/components/Icons';
import { useAnnouncer } from '@/store/announcer';
import { useDataStore } from '@/store/dataStore';

const PLAYED_RESET_MS = 4000;

type PlayState = 'idle' | 'busy' | 'played' | 'failed';

export interface PlayLabels {
  idle: string;
  busy: string;
  played: string;
  failed: string;
}

const PLAY_LABELS: PlayLabels = {
  idle: 'Play',
  busy: 'Starting…',
  played: 'Playing',
  failed: 'Play',
};

interface PlayButtonProps {
  /** Starts the music. Resolves once Valence has confirmed it plays. */
  play: () => Promise<unknown>;
  ariaLabel: string;
  onFailure: (message: string) => void;
  labels?: PlayLabels;
  icon?: IconName;
  /** Show the label next to the icon. Rows leave it off and show the label as a tooltip. */
  showLabel?: boolean;
  className?: string;
}

export function PlayButton({
  play,
  ariaLabel,
  onFailure,
  labels = PLAY_LABELS,
  icon = 'play',
  showLabel = false,
  className = 'btn btn-compact btn-play',
}: PlayButtonProps) {
  const [state, setState] = useState<PlayState>('idle');

  useEffect(() => {
    if (state !== 'played') return;
    const timer = window.setTimeout(() => {
      setState('idle');
    }, PLAYED_RESET_MS);
    return () => {
      window.clearTimeout(timer);
    };
  }, [state]);

  const start = async () => {
    setState('busy');
    onFailure('');
    try {
      await play();
      setState('played');
      useAnnouncer.getState().announce(`${ariaLabel}: ${labels.played}`);
    } catch (error) {
      setState('failed');
      onFailure(error instanceof ApiError ? error.message : 'Valence could not play it.');
    }
    // A tap that failed may have changed the group too, and it is in the list of taps.
    useDataStore.getState().reloadLive();
  };

  const label = labels[state];
  const shown: IconName = state === 'played' ? 'check' : state === 'failed' ? 'alert' : icon;
  return (
    <button
      type="button"
      className={showLabel ? className : `${className} btn-icon`}
      data-state={state}
      disabled={state === 'busy'}
      aria-label={ariaLabel}
      title={showLabel ? undefined : label}
      onClick={() => void start()}
    >
      <Icon name={shown} />
      <span className={showLabel ? undefined : 'sr-only'}>{label}</span>
    </button>
  );
}
