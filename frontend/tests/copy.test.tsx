/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { CopyButton } from '@/components/CopyButton';
import { LinkNote } from '@/components/LinkNote';
import { isLoopback } from '@/lib/links';

/** Over plain http a browser has no clipboard object. This stands in for its older command. */
function plainHttpBrowser(works: boolean): string[] {
  const copied: string[] = [];
  Reflect.deleteProperty(navigator, 'clipboard');
  const execCommand = (command: string) => {
    const field = document.activeElement;
    if (!works || command !== 'copy' || !(field instanceof HTMLTextAreaElement)) return false;
    copied.push(field.value.slice(field.selectionStart, field.selectionEnd));
    return true;
  };
  Object.defineProperty(document, 'execCommand', { value: execCommand, configurable: true });
  return copied;
}

afterEach(() => {
  cleanup();
  Reflect.deleteProperty(document, 'execCommand');
});

describe('copying on a plain http address', () => {
  it('copies the whole text and gives the button its focus back', async () => {
    const copied = plainHttpBrowser(true);
    render(<CopyButton label="Copy link" text="http://192.0.2.5:8785/v1/play/k7m2q9xw" />);
    const button = screen.getByRole('button', { name: 'Copy link' });
    button.focus();
    fireEvent.click(button);
    expect(await screen.findByText('Copied')).toBeInTheDocument();
    expect(copied).toEqual(['http://192.0.2.5:8785/v1/play/k7m2q9xw']);
    expect(document.querySelector('textarea')).toBeNull();
    expect(button).toHaveFocus();
  });

  it('says so when the browser refuses', async () => {
    plainHttpBrowser(false);
    render(<CopyButton label="Copy link" text="x" />);
    fireEvent.click(screen.getByRole('button', { name: 'Copy link' }));
    expect(await screen.findByText('Copy failed')).toBeInTheDocument();
    expect(document.querySelector('textarea')).toBeNull();
  });
});

describe('links that only work on this computer', () => {
  it('knows the names a computer has for itself', () => {
    for (const name of ['localhost', '127.0.0.1', '127.0.0.53', '[::1]', 'valence.localhost']) {
      expect(isLoopback(name), name).toBe(true);
    }
    for (const name of ['192.0.2.5', 'player-1.local', 'valence.example.com', '127.example.com']) {
      expect(isLoopback(name), name).toBe(false);
    }
  });

  it('warns only when the page was opened under such a name', () => {
    const { rerender } = render(<LinkNote hostname="127.0.0.1" />);
    expect(screen.getByRole('note')).toHaveTextContent('work only on this computer');
    rerender(<LinkNote hostname="192.0.2.5" />);
    expect(screen.queryByRole('note')).toBeNull();
  });
});
