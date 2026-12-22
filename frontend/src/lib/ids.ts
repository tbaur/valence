/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

/** Must match ID_ALPHABET and ID_LENGTH in backend/app/ids.py. No 0, 1, l, or o. */
export const ID_ALPHABET = 'abcdefghijkmnpqrstuvwxyz23456789';
export const ID_LENGTH = 8;

/**
 * A fresh scene or action id. The alphabet has 32 characters, so a byte modulo 32 is unbiased.
 * It starts with a letter, because YAML reads an id of digits alone as a number.
 */
export function newId(): string {
  for (;;) {
    const bytes = crypto.getRandomValues(new Uint8Array(ID_LENGTH));
    const id = Array.from(bytes, (byte) => ID_ALPHABET[byte % ID_ALPHABET.length]).join('');
    if (/^[a-z]/.test(id)) return id;
  }
}
