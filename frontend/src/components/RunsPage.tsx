/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { useState } from 'react';
import { replayRun } from '@/api/client';
import type { Run } from '@/api/types';
import { PageHead } from '@/components/Layout';
import { PageState } from '@/components/PageState';
import { PlayButton, type PlayLabels } from '@/components/PlayButton';
import { useResource } from '@/hooks/useResource';
import { activityLine } from '@/lib/format';

const RUN_AGAIN: PlayLabels = {
  idle: 'Run again',
  busy: 'Starting…',
  played: 'Ran',
  failed: 'Run again',
};

export function RunsPage() {
  const { data, error, refresh, isRefreshing } = useResource('runs');
  const runs = data ?? [];

  return (
    <div className="page">
      <PageHead
        crumbs={[{ label: 'Library' }]}
        title="Activity"
        sub="The last 25 taps. Older ones are only in the log."
        actions={
          <button
            type="button"
            className="btn btn-compact"
            disabled={isRefreshing}
            onClick={() => void refresh()}
          >
            Refresh
          </button>
        }
      />
      <PageState
        error={error}
        hasData={data !== undefined}
        isEmpty={runs.length === 0}
        emptyText="No taps yet."
      >
        <RunList runs={runs} />
      </PageState>
    </div>
  );
}

/** Runs as rows. Each one opens to show its steps. */
export function RunList({ runs }: { runs: Run[] }) {
  return (
    <ul className="list">
      {runs.map((run) => (
        <RunRow key={`${run.request_id}-${run.started_at}`} run={run} />
      ))}
    </ul>
  );
}

function RunRow({ run }: { run: Run }) {
  const [failure, setFailure] = useState('');
  return (
    <li className="run-row">
      <details>
        <summary className="row">
          <span className="status" data-tone={run.ok ? 'ok' : 'danger'}>
            <span className="status-dot" aria-hidden="true" />
            {run.ok ? 'OK' : 'Failed'}
          </span>
          <span className="row-main">
            <span className="row-title">{run.name}</span>
            <span className="row-sub">{run.message}</span>
          </span>
          <span className="row-end faint">{activityLine(run.started_at, run.duration_ms)}</span>
          <PlayButton
            play={() => replayRun(run)}
            ariaLabel={`Run again ${run.name}`}
            onFailure={setFailure}
            labels={RUN_AGAIN}
            icon="replay"
          />
        </summary>
        <div className="run-detail">
          <ol className="run-steps">
            {run.steps.map((step, index) => (
              <li key={index}>{step}</li>
            ))}
          </ol>
          <p className="faint">
            {run.kind} <code>{run.target_id}</code> · request <code>{run.request_id}</code>
            {run.down.length > 0 ? ` · not answering: ${run.down.join(', ')}` : ''}
            {run.left_out.length > 0 ? ` · did not join: ${run.left_out.join(', ')}` : ''}
          </p>
        </div>
      </details>
      {failure ? (
        <p className="run-failure" role="alert">
          {failure}
        </p>
      ) : null}
    </li>
  );
}
