/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { useEffect, useState } from 'react';
import { Icon } from '@/components/Icons';
import { copyText } from '@/lib/clipboard';
import { useAnnouncer } from '@/store/announcer';

const RESET_MS = 2000;

type CopyState = 'idle' | 'copied' | 'failed';

interface CopyButtonProps {
  label: string;
  /** The text, or a function that builds it when the button is pressed. Safari only
   * allows the write during the click, so the function must not wait on anything. */
  text: string | (() => string);
  /** Show only the icon, with the label as the tooltip and the accessible name. */
  iconOnly?: boolean;
  /** The accessible name while idle, when it should say more than the label, such as which row. */
  ariaLabel?: string;
  className?: string;
}

export function CopyButton({
  label,
  text,
  iconOnly = false,
  ariaLabel,
  className = 'btn btn-compact',
}: CopyButtonProps) {
  const [state, setState] = useState<CopyState>('idle');

  useEffect(() => {
    if (state === 'idle') return;
    const timer = window.setTimeout(() => {
      setState('idle');
    }, RESET_MS);
    return () => {
      window.clearTimeout(timer);
    };
  }, [state]);

  const copy = async () => {
    const { announce } = useAnnouncer.getState();
    try {
      await copyText(typeof text === 'string' ? text : text());
      setState('copied');
      announce('Copied');
    } catch {
      setState('failed');
      announce('Copy failed');
    }
  };

  const shown = state === 'copied' ? 'Copied' : state === 'failed' ? 'Copy failed' : label;
  const name = state === 'idle' && ariaLabel ? ariaLabel : iconOnly ? shown : undefined;
  return (
    <button
      type="button"
      className={iconOnly ? `${className} btn-icon` : className}
      data-state={state}
      aria-label={name}
      title={iconOnly ? shown : undefined}
      onClick={() => void copy()}
    >
      <Icon name={state === 'copied' ? 'check' : state === 'failed' ? 'alert' : 'copy'} />
      {iconOnly ? null : <span>{shown}</span>}
    </button>
  );
}
