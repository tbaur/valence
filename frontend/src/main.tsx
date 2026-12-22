/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { StrictMode } from 'react';
import { flushSync } from 'react-dom';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router';
import { App } from '@/App';
import { ErrorBoundary } from '@/components/ErrorBoundary';
import { resumeData } from '@/store/reloadHandoff';
import '@/styles/global.css';

const root = document.getElementById('root');
if (!root) {
  throw new Error('Root element #root not found');
}

const resumed = resumeData();

// Synchronous, because the browser may paint between this script and a scheduled first render.
// After a reload that would be one empty frame.
flushSync(() => {
  createRoot(root).render(
    <StrictMode>
      <ErrorBoundary>
        <BrowserRouter>
          <App resumed={resumed} />
        </BrowserRouter>
      </ErrorBoundary>
    </StrictMode>,
  );
});
