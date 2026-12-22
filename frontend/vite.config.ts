/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import type { Plugin } from 'vite';
import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const rootDir = path.dirname(fileURLToPath(import.meta.url));

/**
 * Hold the first paint until the app has rendered. The script is a module, so the browser may
 * otherwise paint the empty page while it checks its cache for the file, and a reload blinks.
 * Vite drops the attribute from index.html, so it is added to the finished page.
 */
function renderBlockingEntry(): Plugin {
  const entry = '<script type="module" crossorigin';
  return {
    name: 'render-blocking-entry',
    apply: 'build',
    transformIndexHtml: {
      order: 'post',
      handler: (html) => {
        if (!html.includes(entry)) throw new Error('index.html has no module script to block on');
        return html.replace(entry, '<script type="module" blocking="render" crossorigin');
      },
    },
  };
}

export default defineConfig({
  plugins: [react(), renderBlockingEntry()],
  resolve: {
    alias: {
      '@': path.resolve(rootDir, './src'),
    },
  },
  server: {
    host: '127.0.0.1',
    port: 8786,
    strictPort: true,
    proxy: {
      '/v1': {
        target: `http://127.0.0.1:${process.env.VALENCE_PORT ?? '8785'}`,
        changeOrigin: true,
      },
    },
  },
  test: {
    environment: 'jsdom',
    pool: 'vmThreads',
    setupFiles: ['./tests/setup.ts'],
    globals: true,
    coverage: {
      provider: 'v8',
      reporter: ['text'],
      include: ['src/**/*.{ts,tsx}'],
      exclude: ['src/main.tsx', 'src/vite-env.d.ts'],
      thresholds: {
        lines: 98,
        functions: 98,
        statements: 98,
        branches: 92,
      },
    },
  },
});
