/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import { useState } from 'react';
import { Link } from 'react-router';
import { api } from '@/api/client';
import type { Action } from '@/api/types';
import { CopyButton } from '@/components/CopyButton';
import { PageHead, Section } from '@/components/Layout';
import { LinkNote } from '@/components/LinkNote';
import { PageState } from '@/components/PageState';
import { PlayButton, type PlayLabels } from '@/components/PlayButton';
import { useResource } from '@/hooks/useResource';
import { actionSummary, groupTitle } from '@/lib/format';
import { actionLink } from '@/lib/links';

const RUN: PlayLabels = { idle: 'Run', busy: 'Running…', played: 'Done', failed: 'Run' };

export function ActionsPage() {
  const { data, error } = useResource('actions');
  const actions = data ?? [];
  const byGroup = new Map<string, Action[]>();
  for (const action of actions) {
    if (!action.group) continue;
    byGroup.set(action.group, [...(byGroup.get(action.group) ?? []), action]);
  }
  const house = actions.filter((action) => !action.group);

  return (
    <div className="page">
      <PageHead
        crumbs={[{ label: 'Actions' }]}
        title="Grouping"
        sub={
          <>
            Actions change the grouping without starting music. You start them with a Shortcut, like
            a scene.{' '}
            <Link to="/shortcuts" className="inline-link">
              How to make the Shortcut
            </Link>
          </>
        }
      />
      <LinkNote />
      <PageState
        error={error}
        hasData={data !== undefined}
        isEmpty={actions.length === 0}
        emptyText="No actions in the config."
      >
        <div className="stack">
          {[...byGroup].map(([group, items]) => (
            <Section key={group} title={`On ${groupTitle(group)}`}>
              <ActionList actions={items} />
            </Section>
          ))}
          {house.length > 0 ? (
            <Section title="Every player">
              <ActionList actions={house} />
            </Section>
          ) : null}
        </div>
      </PageState>
    </div>
  );
}

function ActionList({ actions }: { actions: Action[] }) {
  return (
    <ul className="list">
      {actions.map((action) => (
        <ActionRow key={action.id} action={action} />
      ))}
    </ul>
  );
}

function ActionRow({ action }: { action: Action }) {
  const [failure, setFailure] = useState('');
  return (
    <li className="row">
      <span className="row-main">
        <span className="row-title">{action.name}</span>
        <span className="row-sub">
          {actionSummary(action.do)}
          {action.rooms ? ` ${action.rooms.join(', ')}.` : ''}
        </span>
        {failure ? (
          <span className="row-sub warn" role="alert">
            {failure}
          </span>
        ) : null}
      </span>
      <code className="faint">{action.id}</code>
      <PlayButton
        play={() => api.runAction(action.id)}
        ariaLabel={`Run ${action.name}`}
        onFailure={setFailure}
        labels={RUN}
      />
      <CopyButton
        label="Copy link"
        ariaLabel={`Copy link for ${action.name}`}
        iconOnly
        text={actionLink(window.location.origin, action.id)}
      />
    </li>
  );
}
