/**
 * Copyright (c) 2026 tbaur
 *
 * Licensed under the Apache License, Version 2.0
 * See LICENSE file for full license text
 */

import type { ReactNode } from 'react';
import { useSearchParams } from 'react-router';
import type { Action, Scene } from '@/api/types';
import { CopyButton } from '@/components/CopyButton';
import { PageHead } from '@/components/Layout';
import { LinkNote } from '@/components/LinkNote';
import { PageState } from '@/components/PageState';
import { useResource } from '@/hooks/useResource';
import { actionLink, SHARED_SHORTCUT, sceneLink } from '@/lib/links';

/** Ids use this alphabet, so this one is well formed but never in a config. */
const UNKNOWN_ID = 'zzzzzzzz';

interface Target {
  id: string;
  name: string;
  link: string;
  /** One line that this target could answer with when a tap fails. */
  sampleFailure: string;
}

function sceneTarget(scene: Scene, origin: string): Target {
  const sampleFailure =
    scene.source.kind === 'album'
      ? `No album play link has been read yet, so ${scene.name} cannot play.`
      : `${scene.name} is no longer in ${
          scene.source.kind === 'playlist' ? 'your library' : 'Apple Music radio'
        }.`;
  return {
    id: scene.id,
    name: scene.name,
    link: sceneLink(origin, scene.id),
    sampleFailure,
  };
}

function actionTarget(action: Action, origin: string): Target {
  const sampleFailure =
    action.do === 'stop-all' || action.do === 'break-all'
      ? 'No player answered.'
      : 'A room is in a fixed group. Release it in the BluOS app first.';
  return {
    id: action.id,
    name: action.name,
    link: actionLink(origin, action.id),
    sampleFailure,
  };
}

export function ShortcutsPage() {
  const scenes = useResource('scenes');
  const actions = useResource('actions');
  const [params, setParams] = useSearchParams();
  const origin = window.location.origin;
  const sceneList = [...(scenes.data ?? [])].sort((a, b) => a.name.localeCompare(b.name));
  const targets = [
    ...sceneList.map((scene) => sceneTarget(scene, origin)),
    ...(actions.data ?? []).map((action) => actionTarget(action, origin)),
  ];
  const target = targets.find((item) => item.id === params.get('for')) ?? targets[0];

  return (
    <div className="page">
      <PageHead
        crumbs={[{ label: 'Library' }]}
        title="Shortcuts"
        sub="You make one shared Shortcut that shows errors, then a small one for each scene or action."
      />
      <LinkNote />
      <PageState
        error={scenes.error ?? actions.error}
        hasData={Boolean(scenes.data && actions.data)}
        isEmpty={targets.length === 0}
        emptyText="There are no scenes or actions in the config yet."
      >
        {target ? (
          <ol className="guide">
            <SharedStep />
            <TargetStep
              target={target}
              scenes={sceneList}
              actions={actions.data ?? []}
              onPick={(id) => {
                setParams({ for: id }, { replace: true });
              }}
            />
            <CheckStep target={target} origin={origin} />
          </ol>
        ) : null}
        <Troubleshooting />
      </PageState>
    </div>
  );
}

interface GuideStepProps {
  number: number;
  title: string;
  actions?: ReactNode;
  picture: ReactNode;
  children: ReactNode;
}

function GuideStep({ number, title, actions, picture, children }: GuideStepProps) {
  return (
    <li className="guide-step">
      <div className="guide-step-head">
        <span className="guide-number" aria-hidden="true">
          {number}
        </span>
        <h2>{title}</h2>
        {actions}
      </div>
      <div className="guide-step-body">
        <div className="guide-picture">{picture}</div>
        <div className="guide-text">{children}</div>
      </div>
    </li>
  );
}

function SharedStep() {
  return (
    <GuideStep
      number={1}
      title="Make the shared Shortcut, once"
      picture={
        <ShortcutMock name={SHARED_SHORTCUT}>
          <Step icon="in">
            Receive <Token>any input</Token>
          </Step>
          <Step icon="#">
            Count <Token>Characters</Token> in <Token>Shortcut Input</Token>
          </Step>
          <Step icon="if">
            If <Token>Count</Token> is greater than <Token>0</Token>
          </Step>
          <Step icon="!" tone="red" isIndented>
            Show notification <Token>Shortcut Input</Token>
          </Step>
          <Step icon="if">End If</Step>
        </ShortcutMock>
      }
    >
      <ol className="guide-list">
        <li>
          Name it{' '}
          <CopyButton
            label={SHARED_SHORTCUT}
            className="btn btn-compact btn-code"
            text={SHARED_SHORTCUT}
          />
        </li>
        <li>
          Add <strong>Count</strong>, <strong>If</strong>, and <strong>Show Notification</strong>,
          as in the picture.
        </li>
      </ol>
      <p className="guide-note">
        When a tap fails, Valence answers with one line of text, and this Shortcut shows it. When a
        tap works, nothing shows.
      </p>
    </GuideStep>
  );
}

interface TargetStepProps {
  target: Target;
  scenes: Scene[];
  actions: Action[];
  onPick: (id: string) => void;
}

function TargetStep({ target, scenes, actions, onPick }: TargetStepProps) {
  return (
    <GuideStep
      number={2}
      title="Make one for each scene or action"
      actions={<TargetPicker target={target} scenes={scenes} actions={actions} onPick={onPick} />}
      picture={
        <ShortcutMock name={target.name}>
          <Step icon="url" tone="blue">
            Get contents of <Token>{target.link}</Token>
            <span className="sc-detail">
              Method <Token>POST</Token>
            </span>
          </Step>
          <Step icon="run" tone="purple">
            Run <Token>{SHARED_SHORTCUT}</Token>
          </Step>
        </ShortcutMock>
      }
    >
      <ol className="guide-list">
        <li>
          Add <strong>Get Contents of URL</strong> and paste the link.{' '}
          <CopyButton label="Copy link" className="btn btn-compact" text={target.link} />
        </li>
        <li>
          Tap <strong>Show More</strong> and set Method to <strong>POST</strong>.
        </li>
        <li>
          Add <strong>Run Shortcut</strong> and pick {SHARED_SHORTCUT}.
        </li>
        <li>Give it a name. Siri and the Home Screen use that name.</li>
      </ol>
      <p className="guide-note">For the next one, duplicate it and change the link and the name.</p>
    </GuideStep>
  );
}

function TargetPicker({ target, scenes, actions, onPick }: TargetStepProps) {
  const playlists = scenes.filter((scene) => scene.source.kind === 'playlist');
  const albums = scenes.filter((scene) => scene.source.kind === 'album');
  const stations = scenes.filter((scene) => scene.source.kind === 'station');
  return (
    <select
      className="select"
      aria-label="Show the Shortcut for"
      value={target.id}
      onChange={(event) => {
        onPick(event.target.value);
      }}
    >
      <TargetOptions label="Playlists" items={playlists} />
      <TargetOptions label="Albums" items={albums} />
      <TargetOptions label="Stations" items={stations} />
      <TargetOptions label="Grouping" items={actions} />
    </select>
  );
}

function TargetOptions({ label, items }: { label: string; items: { id: string; name: string }[] }) {
  if (items.length === 0) return null;
  return (
    <optgroup label={label}>
      {items.map((item) => (
        <option key={item.id} value={item.id}>
          {item.name}
        </option>
      ))}
    </optgroup>
  );
}

function CheckStep({ target, origin }: { target: Target; origin: string }) {
  const brokenLink = sceneLink(origin, UNKNOWN_ID);
  return (
    <GuideStep
      number={3}
      title="Run it"
      picture={
        <div className="notice-stage">
          <NotificationMock text={target.sampleFailure} />
        </div>
      }
    >
      <p className="guide-lead">
        If it works, the music starts and nothing shows. If it fails, you get a notification that
        says why, like the one in the picture.
      </p>
      <p className="guide-note">
        To see what a failed tap looks like, use this link, which is not in the config.{' '}
        <CopyButton label="Copy a test link" className="btn btn-compact" text={brokenLink} />
      </p>
    </GuideStep>
  );
}

const MESSAGES: { message: string; fix: string }[] = [
  {
    message: 'This link plays only when a Shortcut sends it a POST…',
    fix: 'Set Method to POST in Get Contents of URL.',
  },
  {
    message: 'Not found',
    fix: 'Part of the link is missing. Copy it again from Valence.',
  },
  {
    message: "This shortcut's link is not in the Valence config.",
    fix: 'Copy the link again from Valence.',
  },
  {
    message: 'Valence only answers on your home network.',
    fix: "Connect to your home network. If you use a VPN into it, add the VPN's range to VALENCE_ALLOWED_NETWORKS.",
  },
  {
    message: 'Valence ignored this request because it came from another website.',
    fix: 'Run the link from the Shortcut, not from a web page.',
  },
  {
    message:
      'Valence does not know this address. Add its name to VALENCE_ALLOWED_HOSTS and restart.',
    fix: "Add the name in the link to that setting, or use the computer's address in the link.",
  },
  {
    message:
      'Valence does not know this reverse proxy. Add its address to VALENCE_TRUSTED_PROXIES and restart.',
    fix: 'Add the address of the computer that the proxy runs on to that setting.',
  },
  {
    message: 'Nothing shows when a tap fails',
    fix: 'In the shared Shortcut, make sure that Count reads Shortcut Input.',
  },
];

function Troubleshooting() {
  return (
    <details className="guide-help">
      <summary>If the notification says something else</summary>
      <dl className="list">
        {MESSAGES.map(({ message, fix }) => (
          <div key={message} className="row">
            <dt className="row-main row-title">{message}</dt>
            <dd className="row-end">{fix}</dd>
          </div>
        ))}
      </dl>
    </details>
  );
}

function ShortcutMock({ name, children }: { name: string; children: ReactNode }) {
  return (
    <figure className="sc-mock" aria-label={`The ${name} Shortcut`}>
      <figcaption className="sc-name">{name}</figcaption>
      <ol className="sc-steps">{children}</ol>
    </figure>
  );
}

interface StepProps {
  icon: string;
  tone?: 'blue' | 'gray' | 'red' | 'purple';
  isIndented?: boolean;
  children: ReactNode;
}

function Step({ icon, tone = 'gray', isIndented = false, children }: StepProps) {
  return (
    <li className="sc-step" data-indented={isIndented}>
      <span className="sc-icon" data-tone={tone} aria-hidden="true">
        {icon}
      </span>
      <span className="sc-text">{children}</span>
    </li>
  );
}

function Token({ children }: { children: ReactNode }) {
  return <span className="sc-token">{children}</span>;
}

function NotificationMock({ text }: { text: string }) {
  return (
    <div className="notice-mock" role="img" aria-label={`Notification: ${text}`}>
      <span className="notice-app" aria-hidden="true" />
      <span className="notice-body">
        <span className="notice-head">
          <span>Shortcuts</span>
          <span>now</span>
        </span>
        <span className="notice-text">{text}</span>
      </span>
    </div>
  );
}
