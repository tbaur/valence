/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { Component, type ErrorInfo, type ReactNode } from 'react';
import { dropHandoff } from '@/store/reloadHandoff';

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false };

  static getDerivedStateFromError(): State {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('ui_error', error, info);
    dropHandoff();
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="page">
          <div className="error-banner" role="alert">
            Something went wrong while showing this page.
          </div>
          <button
            type="button"
            className="btn"
            onClick={() => {
              window.location.reload();
            }}
          >
            Reload
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}
